"""Injectable Windows tool implementations for unified voice control."""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import urllib.parse
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sunflower_windows_agent.remote_desktop import Win32InputBackend
from sunflower_windows_agent.sandbox import resolve_safe_path

# Safe allowlisted Windows hotkeys (mapped to Win32 virtual-key sequences).
ALLOWED_HOTKEYS: dict[str, list[int]] = {
    "new_tab": [0x11, 0x54],          # Ctrl+T
    "close_tab": [0x11, 0x57],        # Ctrl+W
    "reopen_tab": [0x11, 0x10, 0x54], # Ctrl+Shift+T
    "next_tab": [0x11, 0x09],         # Ctrl+Tab
    "prev_tab": [0x11, 0x10, 0x09],   # Ctrl+Shift+Tab
    "refresh": [0x11, 0x52],          # Ctrl+R
    "address_bar": [0x11, 0x4C],      # Ctrl+L
    "switch_app": [0x12, 0x09],       # Alt+Tab
    "close_window": [0x12, 0x73],     # Alt+F4
    "minimize_all": [0x5B, 0x44],     # Win+D
    "copy": [0x11, 0x43],             # Ctrl+C
    "paste": [0x11, 0x56],            # Ctrl+V
    "undo": [0x11, 0x5A],             # Ctrl+Z
    "select_all": [0x11, 0x41],       # Ctrl+A
    "enter": [0x0D],                  # Enter
    "escape": [0x1B],                 # Esc
    "space": [0x20],                  # Space
    "page_down": [0x22],              # PageDown
    "page_up": [0x21],                # PageUp
    "volume_up": [0xAF],              # VK_VOLUME_UP
    "volume_down": [0xAE],            # VK_VOLUME_DOWN
    "volume_mute": [0xAD],            # VK_VOLUME_MUTE
    "play_pause": [0xB3],             # VK_MEDIA_PLAY_PAUSE
    "next_track": [0xB0],             # VK_MEDIA_NEXT_TRACK
    "prev_track": [0xB1],             # VK_MEDIA_PREV_TRACK
}

DEFAULT_ALLOWED_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "vscode": ["code"],
    "code": ["code"],
    "chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "browser": ["__default_browser__"],
    "settings": ["__settings__"],
}


def _default_clipboard_get() -> str:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    return result.stdout.rstrip("\r\n")


def _default_clipboard_set(value: str) -> None:
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
        input=value,
        text=True,
        timeout=5,
        check=True,
    )


def _default_app_launcher(exe: str) -> None:
    if exe == "__default_browser__":
        webbrowser.open("https://www.google.com", new=2)
        return
    if exe == "__settings__":
        os.startfile("ms-settings:")  # type: ignore[attr-defined]
        return
    try:
        os.startfile(exe)  # type: ignore[attr-defined]
    except OSError:
        subprocess.Popen([exe], shell=False)


def _default_url_opener(url: str) -> None:
    webbrowser.open(url, new=2)


def _default_hotkey_sender(vk_codes: list[int]) -> None:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    KEYEVENTF_KEYUP = 0x0002
    for vk in vk_codes:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vk_codes):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def _default_text_typer(text: str) -> None:
    Win32InputBackend().type_text(text)


def _default_window_lister() -> list[dict[str, Any]]:
    from sunflower_windows_agent.ui_automation import WindowsUIAutomation

    return WindowsUIAutomation().list_windows()


def _default_shell_runner(command: str) -> str:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return (result.stdout or "") + (result.stderr or "")


def _normalize_http_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("URL must not be empty")
    initial = urllib.parse.urlparse(cleaned)
    if initial.scheme and initial.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Only http/https URLs are allowed: {raw_url}")
    if not initial.scheme:
        cleaned = "https://" + cleaned
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or any(c.isspace() for c in parsed.netloc):
        raise ValueError(f"Only http/https URLs are allowed: {raw_url}")
    return cleaned


@dataclass
class WindowsToolContext:
    allowed_roots: list[Path]
    allowed_apps: dict[str, list[str]]
    clipboard_get: Callable[[], str] = _default_clipboard_get
    clipboard_set: Callable[[str], None] = _default_clipboard_set
    app_launcher: Callable[[str], None] = _default_app_launcher
    shell_runner: Callable[[str], str] = _default_shell_runner
    url_opener: Callable[[str], None] = _default_url_opener
    hotkey_sender: Callable[[list[int]], None] = _default_hotkey_sender
    text_typer: Callable[[str], None] = _default_text_typer
    window_lister: Callable[[], list[dict[str, Any]]] = _default_window_lister


def execute_windows_tool(
    tool_name: str, args: dict[str, Any], ctx: WindowsToolContext
) -> dict[str, Any]:
    if tool_name == "windows.get_system_info":
        return {
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "node": platform.node(),
        }

    if tool_name == "windows.list_windows":
        return {"windows": ctx.window_lister()}

    if tool_name == "windows.list_study_files":
        raw_root = str(args.get("root", "")) or str(ctx.allowed_roots[0])
        safe_root = resolve_safe_path(raw_root, ctx.allowed_roots)
        if not safe_root.exists() or not safe_root.is_dir():
            raise FileNotFoundError(f"Directory not found: {safe_root}")
        files = sorted(str(p) for p in safe_root.rglob("*") if p.is_file())[:200]
        return {"root": str(safe_root), "files": files}

    if tool_name == "windows.read_text_file":
        safe_path = resolve_safe_path(str(args.get("path", "")), ctx.allowed_roots)
        if not safe_path.exists() or not safe_path.is_file():
            raise FileNotFoundError(f"File not found: {safe_path}")
        max_bytes = max(1, min(1_000_000, int(args.get("max_bytes", 16_384))))
        raw = safe_path.read_bytes()
        truncated = len(raw) > max_bytes
        content = raw[:max_bytes].decode("utf-8", errors="replace")
        return {
            "path": str(safe_path),
            "content": content,
            "truncated": truncated,
        }

    if tool_name == "windows.get_clipboard":
        return {"text": ctx.clipboard_get()}

    if tool_name == "windows.set_clipboard":
        text = str(args.get("text", ""))
        ctx.clipboard_set(text)
        return {"ok": True, "length": len(text)}

    if tool_name == "windows.open_url":
        safe_url = _normalize_http_url(str(args.get("url", "")))
        ctx.url_opener(safe_url)
        return {"opened_url": safe_url}

    if tool_name == "windows.search_web":
        query = str(args.get("query", "")).strip()
        if not query:
            raise ValueError("Search query must not be empty")
        url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
        ctx.url_opener(url)
        return {"searched": query, "opened_url": url}

    if tool_name == "windows.open_allowed_app":
        app_name = str(args.get("app_name", "")).strip().lower()
        exe_list = ctx.allowed_apps.get(app_name)
        if not exe_list:
            raise PermissionError(f"App not in Sunflower allowlist: {app_name}")
        ctx.app_launcher(exe_list[0])
        return {"launched": exe_list[0]}

    if tool_name == "windows.press_hotkey":
        name = str(args.get("name", "")).strip().lower().replace(" ", "_").replace("-", "_")
        vk_codes = ALLOWED_HOTKEYS.get(name)
        if not vk_codes:
            raise PermissionError(f"Hotkey not in Sunflower allowlist: {name}")
        ctx.hotkey_sender(vk_codes)
        return {"pressed": name}

    if tool_name == "windows.type_text":
        text = str(args.get("text", ""))
        if not text:
            raise ValueError("Text must not be empty")
        capped = text[:512]
        ctx.text_typer(capped)
        return {"typed_length": len(capped)}

    if tool_name == "windows.delete_file":
        safe_path = resolve_safe_path(str(args.get("path", "")), ctx.allowed_roots)
        if not safe_path.exists() or not safe_path.is_file():
            raise FileNotFoundError(f"File not found: {safe_path}")
        safe_path.unlink()
        return {"deleted": str(safe_path)}

    if tool_name == "windows.run_shell":
        command = str(args.get("command", "")).strip()
        if not command:
            raise ValueError("Command must not be empty")
        output = ctx.shell_runner(command)
        return {"output": output[:32_768]}

    raise PermissionError(f"Unsupported Windows tool: {tool_name}")
