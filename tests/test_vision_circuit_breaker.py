from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent import remote_desktop
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext


def test_vision_circuit_breaker_skips_failing_model_during_cooldown(monkeypatch):
    remote_desktop._MODEL_COOLDOWN.clear()
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    calls = {"count": 0}

    class FailingModels:
        def generate_content(self, **_kwargs):
            calls["count"] += 1
            raise RuntimeError("upstream timeout")

    class FakeClient:
        models = FailingModels()

    monkeypatch.setattr(remote_desktop, "_get_vision_client", lambda _k: FakeClient())

    with pytest.raises(RuntimeError, match="upstream timeout"):
        remote_desktop.analyze_screen_with_gemini(b"\xff\xd8\xff\xd9", "read screen", model="slow-model")
    assert calls["count"] == 1

    # Second call inside the 120s cooldown fails fast without calling generate_content again.
    with pytest.raises(RuntimeError, match="cooldown"):
        remote_desktop.analyze_screen_with_gemini(b"\xff\xd8\xff\xd9", "read screen", model="slow-model")
    assert calls["count"] == 1
    remote_desktop._MODEL_COOLDOWN.clear()


def test_agent_status_reports_timings_ms_and_warmup_helper_safe(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    approvals = ApprovalService("t-secret")
    kill_switch = KillSwitch()
    dispatcher = WindowsDispatcher(
        SafetyGate(approvals, kill_switch),
        WindowsToolContext(
            allowed_roots=[study_root],
            allowed_apps={},
            clipboard_get=lambda: "",
            clipboard_set=lambda _: None,
            app_launcher=lambda _: None,
            shell_runner=lambda cmd: cmd,
        ),
    )
    app = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=PendingApprovalQueue(),
    )
    client = TestClient(app)
    st = client.get("/agent/status").json()
    assert "timings_ms" in st
    assert set(("wake_ms", "fast_match_ms", "uia_ms", "ocr_ms", "vision_ms")).issubset(
        st["timings_ms"].keys()
    )
    client.post("/agent/fast-command", json={"text": "what time is it"})
    st2 = client.get("/agent/status").json()
    assert st2["timings_ms"]["fast_match_ms"] >= 0
