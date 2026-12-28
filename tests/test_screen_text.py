from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.remote_desktop import MonitorRect
from sunflower_windows_agent.screen_text import (
    asks_for_secret,
    draw_set_of_marks,
    find_text_matches,
)
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext
from sunflower_windows_agent.ui_automation import UIElement


def test_find_text_matches_handles_multiword_and_strips_kind():
    lines = [
        [["Submit", 10, 20, 60, 24], ["Order", 76, 20, 50, 24]],
        [["Cancel", 10, 60, 55, 24]],
    ]
    hits = find_text_matches(lines, "the Submit Order button")
    assert len(hits) == 1
    cx, cy, line_text = hits[0]
    assert cx == 68
    assert cy == 32
    assert line_text == "Submit Order"


def test_asks_for_secret_detects_english_and_hindi_passwords():
    assert asks_for_secret([[["Enter", 0, 0, 40, 20], ["password", 45, 0, 70, 20]]]) is True
    assert asks_for_secret([[["पासवर्ड", 0, 0, 60, 20]]]) is True
    assert asks_for_secret([[["Search", 0, 0, 50, 20], ["YouTube", 55, 0, 60, 20]]]) is False


def test_draw_set_of_marks_returns_valid_jpeg_with_marks():
    img = Image.new("RGB", (640, 480), color=(20, 20, 30))
    marks = [
        UIElement(name="Like", type="Button", x=100, y=100, width=40, height=40),
        UIElement(name="", type="Button", x=250, y=150, width=32, height=32),
    ]
    jpeg = draw_set_of_marks(img, marks, box=(0, 0, 640, 480))
    assert jpeg.startswith(b"\xff\xd8")
    decoded = Image.open(BytesIO(jpeg))
    assert decoded.size == (640, 480)
    # Red tag rectangle drawn at top-left corner of first mark (x=80, y=80)
    r, g, b = decoded.getpixel((82, 82))
    assert r > 180 and g < 60 and b < 60


def test_point_screen_uses_local_ocr_before_cloud_and_blocks_share_off_or_password(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    approvals = ApprovalService("pt-secret")
    kill_switch = KillSwitch()
    cloud_calls: list[bytes] = []

    class FakeCapturer:
        def list_monitors(self) -> list[MonitorRect]:
            return [MonitorRect(index=1, left=0, top=0, width=1000, height=500)]

        def capture_jpeg(self, monitor_index: int = 1, max_width: int = 960, quality: int = 60) -> bytes:
            buf = BytesIO()
            Image.new("RGB", (1000, 500), color=(10, 10, 10)).save(buf, format="JPEG")
            return buf.getvalue()

    class FakeUIA:
        def __init__(self, has_pwd: bool = False):
            self.has_pwd = has_pwd

        def list_windows(self, limit: int = 40):
            return []

        def raw_elements(self, app: str = "", fresh: bool = True, include_unnamed: bool = True, limit: int = 150):
            return (
                99,
                "TestWin",
                [UIElement(name="", type="Button", x=300, y=200, width=40, height=40, password=self.has_pwd)],
            )

    def fake_ocr(_img):
        return [[["Settings", 100, 50, 80, 20]]]

    def fake_tag_vision(jpeg: bytes, target: str):
        cloud_calls.append(jpeg)
        return "1"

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
        ui_automation=FakeUIA(has_pwd=False),
        ocr_reader=fake_ocr,
        tag_vision_fn=fake_tag_vision,
        remote_control_enabled=True,
    )
    client = TestClient(app)

    # Local OCR works immediately even when cloud screen share is OFF (nothing leaves PC).
    ocr_hit = client.post("/agent/screen/point", json={"target": "Settings"})
    assert ocr_hit.status_code == 200
    assert ocr_hit.json()["ok"] is True
    assert ocr_hit.json()["method"] == "ocr_local"
    assert cloud_calls == []

    # Cloud Set-of-Marks fallback blocked while Share Screen is OFF.
    blocked = client.post("/agent/screen/point", json={"target": "heart icon"})
    assert blocked.status_code == 403

    # Turn Share Screen ON -> Set-of-Marks picks tag #1 -> returns normalized (0.3, 0.4).
    client.post("/agent/screen/share", json={"enabled": True})
    som_hit = client.post("/agent/screen/point", json={"target": "heart icon"})
    assert som_hit.status_code == 200
    assert som_hit.json()["method"] == "set_of_marks"
    assert som_hit.json()["x"] == 0.3
    assert som_hit.json()["y"] == 0.4
    assert len(cloud_calls) == 1

    # Password field visible -> refuses to upload screenshot even with Share Screen ON.
    pwd_app = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=PendingApprovalQueue(),
        screen_capturer=FakeCapturer(),
        ui_automation=FakeUIA(has_pwd=True),
        ocr_reader=lambda _img: [],
        tag_vision_fn=fake_tag_vision,
        remote_control_enabled=True,
    )
    pwd_client = TestClient(pwd_app)
    pwd_client.post("/agent/screen/share", json={"enabled": True})
    pwd_blocked = pwd_client.post("/agent/screen/point", json={"target": "eye icon"})
    assert pwd_blocked.status_code == 403
    assert "password" in pwd_blocked.json()["detail"].lower()
