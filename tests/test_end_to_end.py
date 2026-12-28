import base64
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from sunflower_control_api.app import create_app
from sunflower_control_api.config import Settings
from sunflower_control_api.db import create_session_factory, init_db
from sunflower_control_api.study_repo import StudyRepository
from sunflower_protocol import StudyPersona, ToolCallEnvelope
from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_voice_brain.gemini_continuity import (
    ContinuousLiveSession,
    GoAwayEvent,
    HandleExpiredError,
)
from sunflower_voice_brain.study_engine import StudyEngine
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.tools import WindowsToolContext


class FakeLiveSocket:
    def __init__(self, resume_handle: str | None = None, seed_prompt: str | None = None):
        self.resume_handle = resume_handle
        self.seed_prompt = seed_prompt
        self.closed = False

    async def send_text(self, text: str) -> None:
        pass

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_full_sunflower_end_to_end_lifecycle(tmp_path: Path):
    # 1. Control API setup & pair Windows PC + iPhone
    db_path = tmp_path / "e2e.db"
    settings = Settings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        jwt_secret="e2e-jwt-secret-key-at-least-32-bytes-long",
        pairing_code="e2e-pair",
    )
    client = TestClient(create_app(settings))

    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    ch = client.post("/pair/challenge").json()
    sig = base64.b64encode(priv.sign(ch["nonce"].encode("utf-8"))).decode("ascii")
    paired = client.post(
        "/pair/confirm",
        json={
            "challenge_id": ch["challenge_id"],
            "pairing_code": "e2e-pair",
            "device_name": "Main iPhone",
            "platform": "ios",
            "public_key_b64": pub_b64,
            "signature_b64": sig,
        },
    ).json()
    device_id = paired["device"]["id"]
    headers = {"Authorization": f"Bearer {paired['access_token']}"}
    assert paired["device"]["capabilities"]["remote_input"] is False

    # 2. Study session + GoAway reconnect + expired-handle re-seed
    engine_db, factory = create_session_factory(settings.database_url)
    init_db(engine_db)
    with factory() as db:
        repo = StudyRepository(db)
        sess = repo.create_session("Computer Networks", StudyPersona.CLASSIC, 120)
        repo.append_turn(sess.id, "user", "Walk me through TCP 3-way handshake.")
        repo.update_checkpoint(
            sess.id,
            rolling_summary="Covered SYN, SYN-ACK, ACK.",
            last_resumption_handle="h-live",
            current_beat="explain",
        )

        sockets: list[FakeLiveSocket] = []

        async def sock_factory(resume_handle: str | None, seed_prompt: str | None):
            if resume_handle == "h-expired":
                raise HandleExpiredError("expired")
            s = FakeLiveSocket(resume_handle, seed_prompt)
            sockets.append(s)
            return s

        live = ContinuousLiveSession(sock_factory, repo, sess.id, StudyPersona.CLASSIC)
        await live.start()
        await live.handle_go_away(GoAwayEvent(55, "h-expired"))
        assert sockets[-1].seed_prompt is not None
        assert "SYN, SYN-ACK, ACK" in sockets[-1].seed_prompt

        study_engine = StudyEngine("Computer Networks", StudyPersona.CLASSIC, 120)
        study_engine.record_mastered("TCP Handshake")
        study_engine.add_flashcard("TCP handshake steps?", "SYN, SYN-ACK, ACK")
        markdown = study_engine.export_markdown("Covered TCP reliably.")
        assert "TCP Handshake" in markdown

        concept = repo.upsert_concept("Networks", "TCP Handshake", 90)
        card = repo.add_flashcard(concept.id, "TCP handshake steps?", "SYN, SYN-ACK, ACK")
        reviewed = repo.review_flashcard(card.id, quality=5, now=datetime.now(UTC))
        assert reviewed.interval_days == 1

    # 3. Sandboxed Windows agent: safe read, blocked delete, approved delete, kill switch
    study_root = tmp_path / "study"
    study_root.mkdir()
    note = study_root / "tcp.md"
    note.write_text("SYN -> SYN-ACK -> ACK", encoding="utf-8")

    approvals = ApprovalService("e2e-approval-secret")
    kill_switch = KillSwitch()
    dispatcher = WindowsDispatcher(
        SafetyGate(approvals, kill_switch),
        WindowsToolContext(
            allowed_roots=[study_root],
            allowed_apps={"notepad": ["notepad.exe"]},
            clipboard_get=lambda: "",
            clipboard_set=lambda _: None,
            app_launcher=lambda _: None,
            shell_runner=lambda cmd: cmd,
        ),
    )

    read_res = dispatcher.dispatch(
        ToolCallEnvelope(
            call_id="1",
            device_id="win-1",
            tool_name="windows.read_text_file",
            args={"path": str(note)},
            requested_at=datetime.now(UTC),
        )
    )
    assert read_res.ok is True
    assert "SYN-ACK" in read_res.output["content"]

    del_call = ToolCallEnvelope(
        call_id="2",
        device_id="win-1",
        tool_name="windows.delete_file",
        args={"path": str(note)},
        requested_at=datetime.now(UTC),
    )
    assert dispatcher.dispatch(del_call).ok is False
    assert note.exists()

    token = approvals.issue(del_call)
    assert dispatcher.dispatch(del_call.model_copy(update={"approval_token": token})).ok is True
    assert not note.exists()

    kill_switch.trigger("test stop")
    assert dispatcher.dispatch(
        ToolCallEnvelope(
            call_id="3",
            device_id="win-1",
            tool_name="windows.get_system_info",
            args={},
            requested_at=datetime.now(UTC),
        )
    ).ok is False

    # 4. Revoke device -> JWT instantly rejected
    assert client.delete(f"/devices/{device_id}", headers=headers).status_code == 200
    assert client.get("/devices", headers=headers).status_code == 401
