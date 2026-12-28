"""Zero-LLM instant local command matcher (< 1 ms) for everyday Windows PC actions."""

from __future__ import annotations

import re
from datetime import datetime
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

_SITE_LABELS: dict[str, str] = {
    "https://www.youtube.com": "YouTube",
    "https://www.google.com": "Google",
    "https://github.com": "GitHub",
    "https://mail.google.com": "Gmail",
    "https://chatgpt.com": "ChatGPT",
    "https://www.wikipedia.org": "Wikipedia",
    "https://www.reddit.com": "Reddit",
    "https://www.instagram.com": "Instagram",
    "https://web.whatsapp.com": "WhatsApp",
    "https://www.netflix.com": "Netflix",
    "https://open.spotify.com": "Spotify",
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
    "last tab": "prev_tab",
    "refresh": "refresh",
    "reload": "refresh",
    "go back": "browser_back",
    "back": "browser_back",
    "previous page": "browser_back",
    "go forward": "browser_forward",
    "forward": "browser_forward",
    "next page": "browser_forward",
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
    "scroll down a bit": "page_down",
    "page down": "page_down",
    "scroll up": "page_up",
    "scroll up a bit": "page_up",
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

_HOTKEY_REPLIES: dict[str, str] = {
    "new_tab": "New tab.",
    "close_tab": "Closed tab.",
    "reopen_tab": "Reopened tab.",
    "next_tab": "Next tab.",
    "prev_tab": "Previous tab.",
    "refresh": "Refreshed.",
    "browser_back": "Going back.",
    "browser_forward": "Going forward.",
    "switch_app": "Switched app.",
    "minimize_all": "Showing desktop.",
    "page_down": "Scrolled down.",
    "page_up": "Scrolled up.",
    "volume_up": "Volume up.",
    "volume_down": "Volume down.",
    "volume_mute": "Mute toggled.",
    "play_pause": "Done.",
    "next_track": "Next track.",
    "prev_track": "Previous track.",
}

_DELETE_RE = re.compile(r"\b(?:delete|remove|erase|format|uninstall)\b")
_FILLER_RE = re.compile(r"^(?:please|can you|could you|just|now)\s+")
_TIME_RE = re.compile(
    r"^(?:what(?:'s| is) the time(?: right now| now)?|what time is it(?: now)?|time(?: now)?|time kya hai)$"
)
_DATE_RE = re.compile(
    r"^(?:what(?:'s| is) (?:the )?(?:date|day)(?: today)?|what day is (?:it|today)|today'?s date)$"
)
_LOCK_RE = re.compile(r"^lock (?:my |the )?(?:pc|computer|laptop|screen|system)$")
_OPEN_IN_BROWSER_RE = re.compile(
    r"^open\s+(?:the\s+)?(.+?)\s+in\s+(brave|chrome|edge|firefox)(?:\s+browser)?$"
)
_OPEN_SIMPLE_RE = re.compile(r"^(?:open|launch|start)\s+(?:the\s+)?(.+?)$")
_SEARCH_RE = re.compile(
    r"^(?:search(?:\s+google)?(?:\s+for)?|google)\s+(.+?)(?:\s+in\s+(brave|chrome|edge|firefox))?$"
)
_EAGER_SPLIT_RE = re.compile(
    r"^(?:please\s+)?((?:open|launch|start)\s+(?:the\s+)?[a-z0-9 .-]+?)\s*(?:,|\band then\b|\band\b)\s+(.+)$"
)


def _clean_text(raw_text: str) -> str:
    cleaned = re.sub(r"[.!?,]+$", "", raw_text.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned)
    while True:
        stripped = _FILLER_RE.sub("", cleaned)
        if stripped == cleaned:
            break
        cleaned = stripped
    return cleaned


def match_fast_command(raw_text: str) -> tuple[str, dict[str, Any]] | None:
    """Return (tool_name, args) for instant local execution, or None to use AI."""
    if not raw_text:
        return None
    cleaned = _clean_text(raw_text)
    if not cleaned:
        return None

    # Never shortcut destructive commands.
    if _DELETE_RE.search(cleaned):
        return None

    if _TIME_RE.fullmatch(cleaned):
        now_str = datetime.now().strftime("%I:%M %p").lstrip("0")
        return ("local.say", {"text": f"It's {now_str}."})

    if _DATE_RE.fullmatch(cleaned):
        today = datetime.now().strftime("%A, %d %B %Y").replace(" 0", " ")
        return ("local.say", {"text": f"Today is {today}."})

    if _LOCK_RE.fullmatch(cleaned):
        return ("windows.lock_pc", {})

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


def split_eager_open(raw_text: str) -> tuple[tuple[str, dict[str, Any]] | None, str]:
    """Split 'open X and <rest>' so X launches immediately before calling the AI model."""
    if not raw_text:
        return (None, "")
    cleaned = re.sub(r"[.!?]+$", "", raw_text.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned)
    if _DELETE_RE.search(cleaned):
        return (None, "")
    m = _EAGER_SPLIT_RE.match(cleaned)
    if not m:
        return (None, "")
    first_clause = m.group(1).strip()
    rest = m.group(2).strip()
    matched = match_fast_command(first_clause)
    if matched is None or matched[0] not in ("windows.open_allowed_app", "windows.open_url"):
        return (None, "")
    return (matched, rest)


def format_fast_reply(
    tool_name: str, args: dict[str, Any], result: dict[str, Any] | None = None
) -> str:
    """Return a crisp 1-4 word spoken reply for an instant local command."""
    if tool_name == "local.say":
        return str(args.get("text", "Done."))
    if tool_name == "windows.open_url":
        url = str(args.get("url", ""))
        label = _SITE_LABELS.get(url) or url.removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]
        return f"Opening {label}." if label else "Opened."
    if tool_name == "windows.open_allowed_app":
        if result and result.get("reused_window"):
            return f"Switched to {str(args.get('app_name', 'app')).title()}."
        return f"Opening {str(args.get('app_name', 'app')).title()}."
    if tool_name == "windows.search_web":
        return f"Searching {str(args.get('query', '')).strip()[:40]}."
    if tool_name == "windows.press_hotkey":
        return _HOTKEY_REPLIES.get(str(args.get("name", "")), "Done.")
    if tool_name == "windows.lock_pc":
        return "Locking PC."
    return "Done."
