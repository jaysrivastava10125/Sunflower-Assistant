from fastapi.testclient import TestClient

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext
from sunflower_windows_agent.wake_listener import (
    LocalWakeWordService,
    build_wake_grammar,
    matches_local_wake,
    normalize_wake_name,
    parse_wake_and_command,
)


def test_matches_local_wake_handles_vosk_phrases():
    assert matches_local_wake("hey sunflower") is True
    assert matches_local_wake("hey sun flower") is True
    assert matches_local_wake("sunflower") is False
    assert matches_local_wake("hi sunflower") is False
    assert matches_local_wake("ok sunflower") is False
    assert matches_local_wake("[unk]") is False
    assert matches_local_wake("[unk] hello") is False
    assert matches_local_wake("the weather") is False


def test_dynamic_room_name_wake_grammar_and_matching():
    assert normalize_wake_name("  Study_Room-2  ") == "study room 2"
    assert normalize_wake_name("") == "sunflower"
    assert matches_local_wake("hey friday", wake_name="friday") is True
    assert matches_local_wake("friday", wake_name="friday") is False
    assert matches_local_wake("hi friday", wake_name="friday") is False
    assert matches_local_wake("hey sunflower", wake_name="friday") is False
    assert matches_local_wake("hey my.room", wake_name="my.room") is True
    assert "hey friday" in build_wake_grammar("friday")
    assert "[unk]" in build_wake_grammar("friday")
    assert "hey sun flower" in build_wake_grammar("sunflower")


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
            self.wake_name = "sunflower"
            self.last_wake_id = 0
            self.last_phrase = ""
            self.last_heard = ""
            self.error = None

        def status(self):
            return {
                "running": self.running,
                "model_ready": True,
                "wake_name": self.wake_name,
                "wake_phrase": f"hey {self.wake_name}",
                "last_wake_id": self.last_wake_id,
                "last_phrase": self.last_phrase,
                "last_heard": self.last_heard,
                "error": self.error,
            }

        def start(self, device_index=None, wake_name="sunflower"):
            self.running = True
            self.wake_name = normalize_wake_name(wake_name)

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
    started = client.post("/agent/wake/start", json={"wake_name": "Friday"}).json()
    assert started["running"] is True
    assert started["wake_phrase"] == "hey friday"
    assert client.post("/agent/wake/stop").json()["running"] is False


def test_local_wake_service_reports_missing_model_cleanly(tmp_path):
    svc = LocalWakeWordService(model_path=tmp_path / "does-not-exist")
    st = svc.status()
    assert st["model_ready"] is False
    assert st["running"] is False


def test_parse_wake_and_command_extracts_trailing_command():
    assert parse_wake_and_command("hey friday open youtube", wake_name="Friday") == (
        True,
        "open youtube",
    )
    assert parse_wake_and_command("hey sunflower, volume up", wake_name="sunflower") == (
        True,
        "volume up",
    )
    assert parse_wake_and_command("hey sun flower mute", wake_name="sunflower") == (
        True,
        "mute",
    )
    assert parse_wake_and_command("hey friday", wake_name="Friday") == (True, "")
    assert parse_wake_and_command("open youtube", wake_name="Friday") == (False, "")
    assert parse_wake_and_command("hi friday open youtube", wake_name="Friday") == (False, "")
    assert parse_wake_and_command("[unk] open youtube", wake_name="Friday") == (False, "")


def test_fast_command_local_say_returns_reply_without_shell(tmp_path):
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
    client = TestClient(
        create_agent_app(
            dispatcher=dispatcher,
            approvals=approvals,
            kill_switch=kill_switch,
            queue=PendingApprovalQueue(),
        )
    )
    res = client.post("/agent/fast-command", json={"text": "what time is it"})
    assert res.status_code == 200
    body = res.json()
    assert body["matched"] is True
    assert body["tool_name"] == "local.say"
    assert ":" in body["reply"]
    assert body["result"]["ok"] is True
