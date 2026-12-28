from pathlib import Path

from fastapi.testclient import TestClient

from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_voice_brain.fast_commands import (
    format_fast_reply,
    match_fast_command,
    split_eager_open,
)
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.server import PendingApprovalQueue, create_agent_app
from sunflower_windows_agent.tools import WindowsToolContext


def test_match_fast_command_handles_common_instant_actions():
    assert match_fast_command("open youtube") == (
        "windows.open_url",
        {"url": "https://www.youtube.com"},
    )
    assert match_fast_command("open youtube in brave") == (
        "windows.open_url",
        {"url": "https://www.youtube.com", "browser": "brave"},
    )
    assert match_fast_command("open calculator") == (
        "windows.open_allowed_app",
        {"app_name": "calculator"},
    )
    assert match_fast_command("open brave") == (
        "windows.open_allowed_app",
        {"app_name": "brave"},
    )
    assert match_fast_command("new tab") == (
        "windows.press_hotkey",
        {"name": "new_tab"},
    )
    assert match_fast_command("close tab") == (
        "windows.press_hotkey",
        {"name": "close_tab"},
    )
    assert match_fast_command("volume up") == (
        "windows.press_hotkey",
        {"name": "volume_up"},
    )
    assert match_fast_command("mute") == (
        "windows.press_hotkey",
        {"name": "volume_mute"},
    )
    assert match_fast_command("search for quantum physics") == (
        "windows.search_web",
        {"query": "quantum physics"},
    )
    # Never shortcuts deletions or open-ended AI questions
    assert match_fast_command("delete important.txt") is None
    assert match_fast_command("explain relativity simply") is None


def test_match_fast_command_extended_instant_actions_and_eager_open():
    # Navigation, scroll, lock, time, date
    assert match_fast_command("go back") == (
        "windows.press_hotkey",
        {"name": "browser_back"},
    )
    assert match_fast_command("go forward") == (
        "windows.press_hotkey",
        {"name": "browser_forward"},
    )
    assert match_fast_command("lock my pc") == ("windows.lock_pc", {})
    time_hit = match_fast_command("what time is it")
    assert time_hit is not None and time_hit[0] == "local.say"
    assert ":" in time_hit[1]["text"]
    date_hit = match_fast_command("what's the date today")
    assert date_hit is not None and date_hit[0] == "local.say"
    assert "Today is" in date_hit[1]["text"]

    # Eager open splits first safe step from remainder
    first, rest = split_eager_open("open brave and search for python tutorials")
    assert first == ("windows.open_allowed_app", {"app_name": "brave"})
    assert rest == "search for python tutorials"

    first_site, rest_site = split_eager_open("open youtube, play lofi music")
    assert first_site == ("windows.open_url", {"url": "https://www.youtube.com"})
    assert rest_site == "play lofi music"

    # Never eager-open delete commands or plain questions
    assert split_eager_open("open folder and delete report.pdf") == (None, "")
    assert split_eager_open("explain how brave works") == (None, "")

    # Concise spoken confirmation text
    assert format_fast_reply("windows.open_url", {"url": "https://www.youtube.com"}) == "Opening YouTube."
    assert format_fast_reply("windows.press_hotkey", {"name": "volume_up"}) == "Volume up."
    assert format_fast_reply("local.say", {"text": "It's 8:20 PM."}) == "It's 8:20 PM."


def test_agent_fast_command_endpoint_executes_without_llm(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    opened: list[str] = []
    pressed: list[list[int]] = []

    approvals = ApprovalService("fast-secret")
    kill_switch = KillSwitch()
    dispatcher = WindowsDispatcher(
        SafetyGate(approvals, kill_switch),
        WindowsToolContext(
            allowed_roots=[study_root],
            allowed_apps={"brave": ["brave.exe"], "notepad": ["notepad.exe"]},
            clipboard_get=lambda: "",
            clipboard_set=lambda _: None,
            app_launcher=lambda _: None,
            shell_runner=lambda cmd: cmd,
            url_opener=opened.append,
            hotkey_sender=pressed.append,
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

    hit = client.post("/agent/fast-command", json={"text": "open youtube"})
    assert hit.status_code == 200
    assert hit.json()["matched"] is True
    assert hit.json()["result"]["ok"] is True
    assert opened == ["https://www.youtube.com"]

    miss = client.post("/agent/fast-command", json={"text": "delete notes.md"})
    assert miss.status_code == 200
    assert miss.json()["matched"] is False
    assert opened == ["https://www.youtube.com"]

    client.post("/agent/kill", json={"reason": "stop"})
    halted = client.post("/agent/fast-command", json={"text": "new tab"})
    assert halted.status_code == 423
    assert pressed == []
