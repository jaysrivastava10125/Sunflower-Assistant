from pathlib import Path

from fastapi.testclient import TestClient

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.remote_desktop import (
    CoordinateMapper,
    InputInjector,
    MonitorRect,
    RemoteInputEvent,
    ScreenCapturer,
)
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext
from sunflower_windows_agent.tray import build_sunflower_icon_image


def test_coordinate_mapper_scales_and_clamps_including_secondary_monitor():
    monitor = MonitorRect(index=2, left=1920, top=100, width=1280, height=720)
    mapper = CoordinateMapper(monitor)

    assert mapper.to_pixels(0.0, 0.0) == (1920, 100)
    assert mapper.to_pixels(0.5, 0.5) == (1920 + 640, 100 + 360)
    assert mapper.to_pixels(1.0, 1.0) == (1920 + 1279, 100 + 719)
    # Out-of-bounds input must clamp safely inside monitor bounds
    assert mapper.to_pixels(-0.5, 2.5) == (1920, 100 + 719)


def test_screen_capturer_encodes_and_resizes_jpeg_via_pillow():
    # Use synthetic RGBA frame (no real monitor dependency in CI/unit tests)
    raw_width, raw_height = 800, 400
    raw_bgra = bytes([0, 179, 245, 255]) * (raw_width * raw_height)

    class FakeGrab:
        size = (raw_width, raw_height)
        bgra = raw_bgra

    class FakeMSS:
        monitors = [
            {"left": 0, "top": 0, "width": raw_width, "height": raw_height},
            {"left": 0, "top": 0, "width": raw_width, "height": raw_height},
        ]

        def grab(self, _rect):
            return FakeGrab()

        def close(self):
            pass

    capturer = ScreenCapturer(mss_factory=FakeMSS)
    monitors = capturer.list_monitors()
    assert len(monitors) == 1
    assert monitors[0].width == 800

    jpeg = capturer.capture_jpeg(monitor_index=1, max_width=400, quality=70)
    assert jpeg[:2] == b"\xff\xd8"  # JPEG SOI marker

    from io import BytesIO
    from PIL import Image

    img = Image.open(BytesIO(jpeg))
    assert img.size == (400, 200)


def test_input_injector_translates_events_with_fake_backend():
    recorded: list[tuple] = []

    class FakeBackend:
        def move_mouse(self, x: int, y: int) -> None:
            recorded.append(("move", x, y))

        def mouse_click(self, button: str, double: bool = False) -> None:
            recorded.append(("click", button, double))

        def mouse_scroll(self, delta_y: int) -> None:
            recorded.append(("scroll", delta_y))

        def type_text(self, text: str) -> None:
            recorded.append(("text", text))

    monitor = MonitorRect(index=1, left=0, top=0, width=1000, height=500)
    injector = InputInjector(backend=FakeBackend())
    injector.apply(RemoteInputEvent(kind="click", x=0.25, y=0.5, button="left"), monitor)
    injector.apply(RemoteInputEvent(kind="scroll", delta_y=-120), monitor)
    injector.apply(RemoteInputEvent(kind="text", text="hello"), monitor)

    assert recorded == [
        ("move", 250, 250),
        ("click", "left", False),
        ("scroll", -120),
        ("text", "hello"),
    ]


def test_agent_screen_and_remote_input_endpoints_fail_closed(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    approvals = ApprovalService("p3-secret")
    kill_switch = KillSwitch()
    recorded: list[str] = []

    class FakeCapturer:
        def list_monitors(self) -> list[MonitorRect]:
            return [MonitorRect(index=1, left=0, top=0, width=1000, height=500)]

        def capture_jpeg(self, monitor_index: int = 1, max_width: int = 1280, quality: int = 65) -> bytes:
            return b"\xff\xd8FAKEJPEG\xff\xd9"

    class FakeInjector:
        def apply(self, event: RemoteInputEvent, monitor: MonitorRect) -> None:
            recorded.append(event.kind)

    dispatcher = WindowsDispatcher(
        SafetyGate(approvals, kill_switch),
        WindowsToolContext(
            allowed_roots=[study_root],
            allowed_apps={},
            clipboard_get=lambda: "",
            clipboard_set=lambda _: None,
            app_launcher=lambda _: None,
            shell_runner=lambda _: "",
        ),
    )

    # Disabled by default -> remote input returns 403
    app_closed = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=PendingApprovalQueue(),
        screen_capturer=FakeCapturer(),
        input_injector=FakeInjector(),
        remote_control_enabled=False,
    )
    c_closed = TestClient(app_closed)
    assert c_closed.post("/agent/remote/input", json={"kind": "click", "x": 0.5, "y": 0.5}).status_code == 403

    # Enabled -> works until kill switch engaged
    app_open = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=PendingApprovalQueue(),
        screen_capturer=FakeCapturer(),
        input_injector=FakeInjector(),
        remote_control_enabled=True,
    )
    c_open = TestClient(app_open)
    assert c_open.get("/agent/screen/monitors").json()[0]["width"] == 1000
    frame = c_open.get("/agent/screen/frame")
    assert frame.status_code == 200
    assert frame.headers["content-type"] == "image/jpeg"

    ok = c_open.post("/agent/remote/input", json={"kind": "click", "x": 0.5, "y": 0.5})
    assert ok.status_code == 200
    assert recorded == ["click"]

    c_open.post("/agent/kill", json={"reason": "stop remote"})
    blocked = c_open.post("/agent/remote/input", json={"kind": "click", "x": 0.5, "y": 0.5})
    assert blocked.status_code == 423
    assert c_open.get("/agent/screen/frame").status_code == 423


def test_build_sunflower_icon_image_returns_rgba_square():
    img = build_sunflower_icon_image(size=64, kill_engaged=False)
    assert img.size == (64, 64)
    assert img.mode == "RGBA"
    img_kill = build_sunflower_icon_image(size=64, kill_engaged=True)
    assert img_kill.size == (64, 64)
    assert img_kill.tobytes() != img.tobytes()
