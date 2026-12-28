from pathlib import Path

import httpx
import pytest

from sunflower_control_api.app import create_app
from sunflower_control_api.config import Settings
from sunflower_control_api.db import create_session_factory, init_db
from sunflower_control_api.study_repo import StudyRepository
from sunflower_protocol import StudyPersona
from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_voice_brain.agent import (
    build_realtime_session_spec,
    check_live_env,
    mark_live_model_failed,
    pick_live_model,
    reset_live_model_cooldowns,
    should_skip_greeting,
)
from sunflower_voice_brain.ingestion import ingest_material
from sunflower_voice_brain.live_tools import SunflowerLiveToolkit
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext


def test_real_pdf_ingestion_with_pymupdf(tmp_path: Path):
    import pymupdf

    pdf_path = tmp_path / "chapter1.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Neural networks learn representations via backpropagation.")
    doc.save(str(pdf_path))
    doc.close()

    chunks = ingest_material(pdf_path, max_chars=200, overlap=20)
    assert len(chunks) == 1
    assert "backpropagation" in chunks[0]


@pytest.mark.asyncio
async def test_live_toolkit_bridges_safe_and_approval_queued_calls(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    note = study_root / "calculus.md"
    note.write_text("Derivative of x^2 is 2x.", encoding="utf-8")

    approvals = ApprovalService("tk-secret")
    kill_switch = KillSwitch()
    dispatcher = WindowsDispatcher(
        SafetyGate(approvals, kill_switch),
        WindowsToolContext(
            allowed_roots=[study_root],
            allowed_apps={"notepad": ["notepad.exe"]},
            clipboard_get=lambda: "hello",
            clipboard_set=lambda _: None,
            app_launcher=lambda _: None,
            shell_runner=lambda cmd: cmd,
        ),
    )
    agent_app = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=PendingApprovalQueue(),
    )

    transport = httpx.ASGITransport(app=agent_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://agent.local") as client:
        toolkit = SunflowerLiveToolkit(agent_client=client, device_id="win-main")

        safe_out = await toolkit.read_study_file(str(note))
        assert safe_out["ok"] is True
        assert "2x" in safe_out["content"]

        opened = await toolkit.open_app("notepad")
        assert opened["ok"] is True
        assert opened["status"] == "executed"

        queued = await toolkit._call_agent("windows.delete_file", {"path": str(note)})
        assert queued["status"] == "pending_approval"
        assert "approval" in queued["spoken_hint"].lower()


def test_build_realtime_session_spec_configures_gemini_live_continuity(monkeypatch):
    monkeypatch.setenv("LIVEKIT_URL", "wss://demo.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "LK_KEY")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "LK_SECRET")
    monkeypatch.setenv("GEMINI_API_KEY", "GEM_KEY")
    monkeypatch.setenv("GEMINI_LIVE_MODEL", "gemini-live-1")

    assert check_live_env() == []
    spec = build_realtime_session_spec(persona=StudyPersona.CLASSIC, mode="study")
    assert spec["model"] == "gemini-live-1"
    assert "Sunflower" in spec["instructions"]
    assert spec["enable_barge_in"] is True
    assert spec["thinking_level"] == "LOW"
    assert spec["silence_duration_ms"] == 250
    assert spec["end_of_speech_sensitivity"] == "HIGH"
    assert spec["live_config"]["contextWindowCompression"] == {"slidingWindow": {}}
    assert "sessionResumption" in spec["live_config"]
    assert "open_url" in spec["tool_names"]
    assert "search_web" in spec["tool_names"]
    assert "focus_window" in spec["tool_names"]
    assert "press_hotkey" in spec["tool_names"]
    assert "type_text" in spec["tool_names"]
    assert "run_shell" in spec["tool_names"]
    assert "read_study_file" in spec["tool_names"]
    assert "open_app" in spec["tool_names"]


def test_study_material_ingest_and_search_repository(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'mat.db').as_posix()}"
    engine, factory = create_session_factory(db_url)
    init_db(engine)

    with factory() as db:
        repo = StudyRepository(db)
        repo.add_material_chunks(
            title="Physics Ch 1",
            file_path="D:/study/ch1.pdf",
            chunks=[
                "Newton's second law states F = ma.",
                "Momentum is the product of mass and velocity.",
            ],
        )
        hits = repo.search_materials("momentum velocity", limit=3)
        assert len(hits) == 1
        assert "mass and velocity" in hits[0].chunk_text


def test_agent_material_endpoints_use_sandboxed_roots(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    doc = study_root / "bio.txt"
    doc.write_text("Mitochondria generate ATP through cellular respiration.", encoding="utf-8")

    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'api.db').as_posix()}",
        jwt_secret="api-jwt-secret-key-at-least-32-bytes-long",
        pairing_code="pair-mat",
    )
    app = create_app(settings)
    app.state.study_roots = [study_root]
    from fastapi.testclient import TestClient

    client = TestClient(app)

    # Pair device
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    ch = client.post("/pair/challenge").json()
    sig = base64.b64encode(priv.sign(ch["nonce"].encode("utf-8"))).decode("ascii")
    tok = client.post(
        "/pair/confirm",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_code": "pair-mat",
            "device_name": "PC",
            "platform": "windows",
            "public_key_b64": pub_b64,
            "signature_b64": sig,
        },
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # Traversal outside study_roots must be rejected
    bad = client.post(
        "/study/materials/ingest",
        json={"file_path": str(tmp_path / "outside.txt")},
        headers=headers,
    )
    assert bad.status_code == 403

    good = client.post(
        "/study/materials/ingest",
        json={"file_path": str(doc), "title": "Biology Notes"},
        headers=headers,
    )
    assert good.status_code == 200
    assert good.json()["chunks_indexed"] >= 1

    search = client.get("/study/materials/search?q=ATP+respiration", headers=headers)
    assert search.status_code == 200
    assert len(search.json()) == 1
    assert "Mitochondria" in search.json()[0]["chunk_text"]


def test_should_skip_greeting_when_initial_command_or_warm_standby():
    assert should_skip_greeting("open youtube") is True
    assert should_skip_greeting("  explain entropy  ") is True
    assert should_skip_greeting("", warm_standby=True) is True
    assert should_skip_greeting("", warm_standby=False) is False


def test_live_model_failover_skips_quota_exhausted_model():
    reset_live_model_cooldowns()
    first = pick_live_model("gemini-live-1")
    assert first == "gemini-live-1"
    mark_live_model_failed("gemini-live-1")
    fallback = pick_live_model("gemini-live-1")
    assert fallback != "gemini-live-1"
    assert fallback in ("gemini-3.1-flash-live-preview", "gemini-4-live")
    reset_live_model_cooldowns()


def test_ui_has_no_warm_link_button():
    html = Path(
        "services/control_api/src/sunflower_control_api/ui/index.html"
    ).read_text(encoding="utf-8")
    assert "warmLinkBtn" not in html
    assert "Warm Link" not in html
