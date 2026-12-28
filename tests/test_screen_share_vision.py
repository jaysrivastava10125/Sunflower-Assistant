from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_voice_brain.live_tools import SunflowerLiveToolkit
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.remote_desktop import MonitorRect, RemoteInputEvent
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext


def make_vision_app(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    approvals = ApprovalService("vision-secret")
    kill_switch = KillSwitch()
    clicks: list[tuple[float | None, float | None, str]] = []
    seen_questions: list[str] = []

    class FakeCapturer:
        def list_monitors(self) -> list[MonitorRect]:
            return [MonitorRect(index=1, left=0, top=0, width=1920, height=1080)]

        def capture_jpeg(self, monitor_index: int = 1, max_width: int = 1280, quality: int = 65) -> bytes:
            return b"\xff\xd8FAKE_SCREEN\xff\xd9"

    class FakeInjector:
        def apply(self, event: RemoteInputEvent, monitor: MonitorRect) -> None:
            clicks.append((event.x, event.y, event.kind))

    def fake_analyzer(jpeg_bytes: bytes, question: str) -> dict:
        assert jpeg_bytes.startswith(b"\xff\xd8")
        seen_questions.append(question)
        return {
            "model": "gemini-3.5-flash-lite",
            "analysis": "YouTube search bar is near (0.45, 0.08). Error text: none.",
        }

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
        screen_capturer=FakeCapturer(),
        input_injector=FakeInjector(),
        vision_analyzer=fake_analyzer,
        remote_control_enabled=True,
    )
    return app, kill_switch, clicks, seen_questions


def test_screen_share_toggle_and_analyze_respect_privacy_and_kill_switch(tmp_path: Path):
    app, _, _, seen_questions = make_vision_app(tmp_path)
    client = TestClient(app)

    # Privacy-first default: off
    assert client.get("/agent/screen/share").json()["enabled"] is False
    assert (
        client.post("/agent/screen/analyze", json={"question": "Read this"}).status_code
        == 403
    )

    # Turn on -> analyze succeeds
    on = client.post("/agent/screen/share", json={"enabled": True})
    assert on.status_code == 200
    assert on.json()["enabled"] is True

    res = client.post("/agent/screen/analyze", json={"question": "Where is search?"})
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert "0.45" in res.json()["analysis"]
    assert seen_questions == ["Where is search?"]

    # Kill switch halts vision reading immediately
    client.post("/agent/kill", json={"reason": "halt"})
    assert (
        client.post("/agent/screen/analyze", json={"question": "Read"}).status_code
        == 423
    )


@pytest.mark.asyncio
async def test_live_toolkit_read_screen_and_click_screen(tmp_path: Path):
    app, _, clicks, _ = make_vision_app(tmp_path)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://agent.local") as client:
        tk = SunflowerLiveToolkit(agent_client=client, device_id="win-1")

        off_res = await tk.read_screen("What is open?")
        assert off_res["ok"] is False
        assert off_res["status"] == "screen_share_disabled"

        await client.post("/agent/screen/share", json={"enabled": True})
        on_res = await tk.read_screen("Where is YouTube search?")
        assert on_res["ok"] is True
        assert "YouTube search bar" in on_res["analysis"]

        click_res = await tk.click_screen(0.45, 0.08)
        assert click_res["ok"] is True
        assert clicks == [(0.45, 0.08, "click")]
