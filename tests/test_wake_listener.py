from fastapi.testclient import TestClient

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext
from sunflower_windows_agent.wake_listener import LocalWakeWordService, matches_local_wake


def test_matches_local_wake_handles_vosk_phrases():
    assert matches_local_wake("hey sunflower") is True
    assert matches_local_wake("hey sun flower") is True
    assert matches_local_wake("sunflower") is False
    assert matches_local_wake("hi sunflower") is False
    assert matches_local_wake("ok sunflower") is False
    assert matches_local_wake("[unk]") is False
    assert matches_local_wake("[unk] hello") is False
    assert matches_local_wake("the weather") is False


def test_wake_endpoints_start_stop_and_status(tmp_path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    approvals = ApprovalService("wake-secret")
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

    class FakeWakeService:
        def __init__(self):
            self.running = False
            self.last_wake_id = 0
            self.last_phrase = ""
            self.last_heard = ""
            self.error = None

        def status(self):
            return {
                "running": self.running,
                "model_ready": True,
                "last_wake_id": self.last_wake_id,
                "last_phrase": self.last_phrase,
                "last_heard": self.last_heard,
                "error": self.error,
            }

        def start(self):
            self.running = True

        def stop(self):
            self.running = False

    fake_wake = FakeWakeService()
    app = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=PendingApprovalQueue(),
        wake_service=fake_wake,
    )
    client = TestClient(app)
    assert client.get("/agent/wake/status").json()["running"] is False
    assert client.post("/agent/wake/start").json()["running"] is True
    assert client.post("/agent/wake/stop").json()["running"] is False


def test_local_wake_service_reports_missing_model_cleanly(tmp_path):
    svc = LocalWakeWordService(model_path=tmp_path / "does-not-exist")
    st = svc.status()
    assert st["model_ready"] is False
    assert st["running"] is False
