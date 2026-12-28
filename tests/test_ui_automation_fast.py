from __future__ import annotations

from sunflower_protocol import RiskTier
from sunflower_protocol.safety import classify_tool
from sunflower_windows_agent.ui_automation import UIElement, WindowsUIAutomation


def test_uia_tools_are_safe_while_delete_stays_destructive():
    assert classify_tool("windows.desktop_elements") == RiskTier.SAFE
    assert classify_tool("windows.desktop_click") == RiskTier.SAFE
    assert classify_tool("windows.desktop_type") == RiskTier.SAFE
    assert classify_tool("windows.delete_file") == RiskTier.DESTRUCTIVE


def test_snapshot_cache_reused_and_stale_id_drift_blocked():
    reads = {"count": 0}
    moved = {"flag": False}
    clicked: list[tuple[int, int, bool, bool]] = []

    def fake_finder(_app: str):
        return (101, "Notepad - Test")

    def fake_reader(_hwnd: int, _include_unnamed: bool):
        reads["count"] += 1
        x = 500 if moved["flag"] else 100
        return [
            UIElement(name="Save", type="Button", x=x, y=200, width=80, height=30, password=False),
            UIElement(name="Password", type="Edit", x=120, y=300, width=200, height=30, password=True),
        ], ["Unsaved changes"]

    uia = WindowsUIAutomation(
        window_finder=fake_finder,
        element_reader=fake_reader,
        click_fn=lambda x, y, double=False, right=False: clicked.append((x, y, double, right)),
        focus_fn=lambda _hwnd: True,
        type_fn=lambda _text: None,
    )

    first = uia.snapshot_elements("Notepad")
    assert first["ok"] is True
    assert first["window"] == "Notepad - Test"
    assert first["has_password"] is True
    assert first["elements"][0] == "#1 Button Save"
    assert reads["count"] == 1

    # Second non-fresh read hits the 15s cache.
    second = uia.snapshot_elements("Notepad", fresh=False)
    assert second["cached"] is True
    assert reads["count"] == 1

    # Clicking #1 while still in place succeeds.
    ok_click = uia.click_element(id=1, app="Notepad")
    assert ok_click["ok"] is True
    assert clicked == [(100, 200, False, False)]

    # Moving the element >12 px invalidates the stale #1 click instead of clicking the wrong spot.
    moved["flag"] = True
    stale_click = uia.click_element(id=1, app="Notepad")
    assert stale_click["ok"] is False
    assert "changed" in stale_click["error"].lower()
    assert len(clicked) == 1


def test_type_in_element_blocks_password_fields():
    typed: list[str] = []

    uia = WindowsUIAutomation(
        window_finder=lambda _app: (202, "Sign In"),
        element_reader=lambda _hwnd, _u: (
            [UIElement(name="Password", type="Edit", x=100, y=100, width=200, height=30, password=True)],
            [],
        ),
        click_fn=lambda *_a, **_kw: None,
        focus_fn=lambda _hwnd: True,
        type_fn=typed.append,
    )

    res = uia.type_in_element("supersecret", field="Password", app="Sign In")
    assert res["ok"] is False
    assert "password" in res["error"].lower()
    assert typed == []


def test_switch_to_tab_finds_matching_tab_item_and_clicks():
    clicked: list[tuple[int, int]] = []
    focused: list[int] = []

    uia = WindowsUIAutomation(
        browser_windows_fn=lambda: [303],
        element_reader=lambda _hwnd, _u: (
            [
                UIElement(name="New Tab", type="TabItem", x=50, y=15, width=100, height=28, password=False),
                UIElement(name="YouTube - Home", type="TabItem", x=200, y=15, width=120, height=28, password=False),
            ],
            [],
        ),
        click_fn=lambda x, y, **_kw: clicked.append((x, y)),
        focus_fn=lambda hwnd: (focused.append(hwnd) or True),
        type_fn=lambda _text: None,
    )

    assert uia.switch_to_tab("https://www.youtube.com") is True
    assert focused == [303]
    assert clicked == [(200, 15)]
    assert uia.switch_to_tab("https://github.com") is False
