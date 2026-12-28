"""Zero-LLM instant local command matcher (< 1 ms) for everyday Windows PC actions."""

from __future__ import annotations

import re
from typing import Any

_KNOWN_SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
    "wikipedia": "https://www.wikipedia.org",
    "reddit": "https://www.reddit.com",
    "instagram": "https://www.instagram.com",
    "whatsapp": "https://web.whatsapp.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
}

_KNOWN_APPS = {
    "brave",
    "brave browser",
    "chrome",
    "google chrome",
    "edge",
    "microsoft edge",
    "firefox",
    "browser",
    "notepad",
    "calculator",
    "calc",
    "paint",
    "explorer",
    "files",
    "file explorer",
    "vscode",
    "vs code",
    "code",
    "settings",
    "task manager",
    "taskmgr",
    "spotify",
    "vlc",
}

_HOTKEY_ALIASES: dict[str, str] = {
    "new tab": "new_tab",
    "open new tab": "new_tab",
    "open a new tab": "new_tab",
    "close tab": "close_tab",
    "close this tab": "close_tab",
    "reopen tab": "reopen_tab",
    "next tab": "next_tab",
    "previous tab": "prev_tab",
    "prev tab": "prev_tab",
    "refresh": "refresh",
    "reload": "refresh",
    "switch app": "switch_app",
    "alt tab": "switch_app",
    "close window": "close_window",
    "minimize all": "minimize_all",
    "show desktop": "minimize_all",
    "copy": "copy",
    "paste": "paste",
    "undo": "undo",
    "select all": "select_all",
    "press enter": "enter",
    "escape": "escape",
    "scroll down": "page_down",
    "page down": "page_down",
    "scroll up": "page_up",
    "page up": "page_up",
    "volume up": "volume_up",
    "turn volume up": "volume_up",
    "increase volume": "volume_up",
    "volume down": "volume_down",
    "turn volume down": "volume_down",
    "decrease volume": "volume_down",
    "mute": "volume_mute",
    "unmute": "volume_mute",
    "toggle mute": "volume_mute",
    "play": "play_pause",
    "pause": "play_pause",
    "play pause": "play_pause",
    "resume": "play_pause",
    "next song": "next_track",
    "next track": "next_track",
    "previous song": "prev_track",
    "prev track": "prev_track",
}

_OPEN_IN_BROWSER_RE = re.compile(
    r"^open\s+(?:the\s+)?(.+?)\s+in\s+(brave|chrome|edge|firefox)(?:\s+browser)?$"
)
_OPEN_SIMPLE_RE = re.compile(r"^(?:open|launch|start)\s+(?:the\s+)?(.+?)$")
_SEARCH_RE = re.compile(
    r"^(?:search(?:\s+google)?(?:\s+for)?|google)\s+(.+?)(?:\s+in\s+(brave|chrome|edge|firefox))?$"
)


def match_fast_command(raw_text: str) -> tuple[str, dict[str, Any]] | None:
    """Return (tool_name, args) for instant local execution, or None to use AI."""
    if not raw_text:
        return None
    cleaned = re.sub(r"[.!?,]+$", "", raw_text.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return None

    # Never shortcut destructive commands.
    if re.search(r"\b(?:delete|remove|erase|format|uninstall)\b", cleaned):
        return None

    if cleaned in _HOTKEY_ALIASES:
        return ("windows.press_hotkey", {"name": _HOTKEY_ALIASES[cleaned]})

    search_m = _SEARCH_RE.match(cleaned)
    if search_m:
        query = search_m.group(1).strip()
        browser = (search_m.group(2) or "").strip()
        args: dict[str, Any] = {"query": query}
        if browser:
            args["browser"] = browser
        return ("windows.search_web", args)

    in_browser_m = _OPEN_IN_BROWSER_RE.match(cleaned)
    if in_browser_m:
        target = in_browser_m.group(1).strip()
        browser = in_browser_m.group(2).strip()
        if target in _KNOWN_SITES:
            return ("windows.open_url", {"url": _KNOWN_SITES[target], "browser": browser})
        if "." in target and " " not in target:
            return ("windows.open_url", {"url": target, "browser": browser})

    open_m = _OPEN_SIMPLE_RE.match(cleaned)
    if open_m:
        target = open_m.group(1).strip()
        if target in _HOTKEY_ALIASES:
            return ("windows.press_hotkey", {"name": _HOTKEY_ALIASES[target]})
        if target in _KNOWN_SITES:
            return ("windows.open_url", {"url": _KNOWN_SITES[target]})
        if target in _KNOWN_APPS:
            return ("windows.open_allowed_app", {"app_name": target})
        if re.fullmatch(r"[a-z0-9-]+\.[a-z]{2,}(?:/[^\s]*)?", target):
            return ("windows.open_url", {"url": target})

    return None
