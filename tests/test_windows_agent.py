import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sunflower_protocol import RiskTier, ToolCallEnvelope
from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.sandbox import PathAccessDenied, resolve_safe_path
from sunflower_windows_agent.tools import WindowsToolContext


def make_call(
    tool_name: str, args: dict | None = None, approval_token: str | None = None
) -> ToolCallEnvelope:
    return ToolCallEnvelope(
        call_id="c-1",
        device_id="win-1",
        tool_name=tool_name,
        args=args or {},
        approval_token=approval_token,
        requested_at=datetime.now(UTC),
    )


def make_dispatcher(tmp_path: Path):
    study_root = tmp_path / "study_notes"
    study_root.mkdir(exist_ok=True)
    clipboard_state = {"text": "initial clip"}
    launched: list[str] = []
    ran_shell: list[str] = []
    audit_events: list[dict] = []

    approvals = ApprovalService("agent-secret", ttl_seconds=120)
    kill_switch = KillSwitch()
    gate = SafetyGate(approvals, kill_switch)
    ctx = WindowsToolContext(
        allowed_roots=[study_root],
        allowed_apps={"notepad": ["notepad.exe"], "vscode": ["code"]},
        clipboard_get=lambda: clipboard_state["text"],
        clipboard_set=lambda value: clipboard_state.__setitem__("text", value),
        app_launcher=lambda exe: launched.append(exe),
        shell_runner=lambda cmd: (ran_shell.append(cmd) or f"ran:{cmd}"),
    )
    dispatcher = WindowsDispatcher(
        safety_gate=gate,
        ctx=ctx,
        audit_callback=audit_events.append,
    )
    return dispatcher, approvals, kill_switch, study_root, launched, ran_shell, audit_events


def test_resolve_safe_path_blocks_traversal_outside_root(tmp_path: Path):
    root = tmp_path / "study"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")

    with pytest.raises(PathAccessDenied):
        resolve_safe_path("../secret.txt", [root])
    with pytest.raises(PathAccessDenied):
        resolve_safe_path(str(outside), [root])
    with pytest.raises(PathAccessDenied):
        resolve_safe_path("sub\\..\\..\\secret.txt", [root])


def test_resolve_safe_path_blocks_symlink_escape(tmp_path: Path):
    root = tmp_path / "study"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")
    link = root / "escape.txt"
    try:
        os.symlink(outside, link)
    except OSError:
        pytest.skip("OS does not permit symlink creation without elevation")

    with pytest.raises(PathAccessDenied):
        resolve_safe_path(str(link), [root])


def test_safe_study_list_and_read_with_truncation(tmp_path: Path):
    dispatcher, _, _, root, _, _, audits = make_dispatcher(tmp_path)
    note = root / "chapter1.md"
    note.write_text("A" * 500, encoding="utf-8")

    listed = dispatcher.dispatch(
        make_call("windows.list_study_files", {"root": str(root)})
    )
    assert listed.ok is True
    assert listed.risk_tier == RiskTier.SAFE
    assert any("chapter1.md" in f for f in listed.output["files"])

    read = dispatcher.dispatch(
        make_call("windows.read_text_file", {"path": str(note), "max_bytes": 100})
    )
    assert read.ok is True
    assert len(read.output["content"]) == 100
    assert read.output["truncated"] is True
    assert len(audits) == 2


def test_open_allowed_app_executes_directly_and_rejects_unlisted(tmp_path: Path):
    dispatcher, _, _, _, launched, _, _ = make_dispatcher(tmp_path)

    bad_call = make_call("windows.open_allowed_app", {"app_name": "powershell"})
    bad_res = dispatcher.dispatch(bad_call)
    assert bad_res.ok is False
    assert launched == []

    good_call = make_call("windows.open_allowed_app", {"app_name": "vscode"})
    good_res = dispatcher.dispatch(good_call)
    assert good_res.ok is True
    assert good_res.risk_tier == RiskTier.SAFE
    assert len(launched) == 1
    assert "code" in launched[0].lower()


def test_unified_voice_pc_control_tools(tmp_path: Path):
    study_root = tmp_path / "study"
    study_root.mkdir()
    opened_urls: list[str] = []
    opened_browser_urls: list[tuple[str, str]] = []
    pressed_keys: list[list[int]] = []
    typed: list[str] = []
    focused: list[str] = []

    approvals = ApprovalService("voice-secret")
    gate = SafetyGate(approvals, KillSwitch())
    ctx = WindowsToolContext(
        allowed_roots=[study_root],
        allowed_apps={"chrome": ["chrome.exe"], "brave": ["brave.exe"]},
        clipboard_get=lambda: "",
        clipboard_set=lambda _: None,
        app_launcher=lambda _: None,
        shell_runner=lambda cmd: cmd,
        url_opener=opened_urls.append,
        browser_url_opener=lambda url, browser, _apps: opened_browser_urls.append((url, browser)),
        hotkey_sender=pressed_keys.append,
        text_typer=typed.append,
        window_lister=lambda: [{"title": "Chrome"}],
        window_focuser=lambda title: (focused.append(title) or f"Window: {title}"),
    )
    dispatcher = WindowsDispatcher(gate, ctx)

    assert dispatcher.dispatch(make_call("windows.open_url", {"url": "youtube.com"})).ok is True
    assert opened_urls[-1] == "https://youtube.com"
    assert dispatcher.dispatch(make_call("windows.open_url", {"url": "youtube.com", "browser": "brave"})).ok is True
    assert opened_browser_urls[-1] == ("https://youtube.com", "brave")
    assert dispatcher.dispatch(make_call("windows.focus_window", {"title": "Brave"})).ok is True
    assert focused == ["Brave"]
    assert dispatcher.dispatch(make_call("windows.open_url", {"url": "javascript:alert(1)"})).ok is False
    assert dispatcher.dispatch(make_call("windows.open_url", {"url": "file:///C:/Windows/win.ini"})).ok is False

    search_res = dispatcher.dispatch(make_call("windows.search_web", {"query": "Newton laws"}))
    assert search_res.ok is True
    assert "google.com/search?q=Newton+laws" in search_res.output["opened_url"]

    assert dispatcher.dispatch(make_call("windows.press_hotkey", {"name": "new_tab"})).ok is True
    assert pressed_keys[-1] == [0x11, 0x54]
    assert dispatcher.dispatch(make_call("windows.press_hotkey", {"name": "format_disk"})).ok is False

    assert dispatcher.dispatch(make_call("windows.type_text", {"text": "Hello Sunflower"})).ok is True
    assert typed == ["Hello Sunflower"]

    wins = dispatcher.dispatch(make_call("windows.list_windows"))
    assert wins.ok is True
    assert wins.output["windows"] == [{"title": "Chrome"}]


def test_destructive_tools_require_single_use_approval(tmp_path: Path):
    dispatcher, approvals, _, root, _, ran_shell, _ = make_dispatcher(tmp_path)
    target = root / "scratch.txt"
    target.write_text("bye", encoding="utf-8")

    # Denied without approval
    denied = dispatcher.dispatch(
        make_call("windows.delete_file", {"path": str(target)})
    )
    assert denied.ok is False
    assert target.exists()

    # Allowed with valid approval
    del_call = make_call("windows.delete_file", {"path": str(target)})
    tok = approvals.issue(del_call)
    ok_res = dispatcher.dispatch(del_call.model_copy(update={"approval_token": tok}))
    assert ok_res.ok is True
    assert not target.exists()

    # Non-deleting shell runs directly; deleting commands are strictly blocked
    shell_ok = dispatcher.dispatch(make_call("windows.run_shell", {"command": "echo hi"}))
    assert shell_ok.ok is True
    assert ran_shell == ["echo hi"]

    for bad_cmd in ("rm important.txt", "del /f C:\\x.txt", "Remove-Item notes.md", "rmdir /s foo"):
        shell_blocked = dispatcher.dispatch(make_call("windows.run_shell", {"command": bad_cmd}))
        assert shell_blocked.ok is False


def test_kill_switch_halts_execution_cleanly(tmp_path: Path):
    dispatcher, _, kill_switch, _, _, _, audits = make_dispatcher(tmp_path)
    kill_switch.trigger("stop now")

    res = dispatcher.dispatch(make_call("windows.get_system_info"))
    assert res.ok is False
    assert res.error == "kill_switch_engaged"
    assert audits[-1]["ok"] is False
