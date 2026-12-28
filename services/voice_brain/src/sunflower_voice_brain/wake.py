"""Dynamic wake-phrase ('Hey {room name}') and sleep-phrase matching helpers."""

from __future__ import annotations

import re

_BASE_SLEEP_TERMS = ("go to sleep", "stop listening", "standby mode", "standby")


def normalize_wake_name(room_name: str | None) -> str:
    """Convert a room name into a clean lowercase spoken phrase (default: 'sunflower')."""
    raw = (room_name or "").strip().lower()
    if not raw:
        return "sunflower"
    cleaned = re.sub(r"[-_]+", " ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "sunflower"


def _build_wake_regex(wake_name: str) -> re.Pattern[str]:
    norm = normalize_wake_name(wake_name)
    parts = [re.escape(norm)]
    if norm == "sunflower":
        parts.append(r"sun\s*flower")
        parts.append(r"__hindi__")
    escaped_name = "|".join(p for p in parts if p != "__hindi__")
    pattern = rf"(?i)(?:^|\b)hey\s*[,!]?\s*(?:{escaped_name})\b[,!.:;\s]*"
    if norm == "sunflower":
        pattern += r"|हे\s*सन\s*फ्लावर[,!.:;\s]*"
    return re.compile(pattern)


def match_wake_phrase(text: str, wake_name: str = "sunflower") -> tuple[bool, str]:
    """Return (matched, trailing_command) when text contains strictly 'Hey {wake_name}'."""
    if not text or not text.strip():
        return False, ""
    match = _build_wake_regex(wake_name).search(text)
    if not match:
        return False, ""
    trailing = text[match.end() :].strip(" ,.!?:;")
    return True, trailing


def is_sleep_phrase(text: str, wake_name: str = "sunflower") -> bool:
    """Return True when text asks Sunflower (or custom room name) to return to standby."""
    if not text or not text.strip():
        return False
    norm = normalize_wake_name(wake_name)
    escaped = re.escape(norm)
    base = "|".join(re.escape(t) for t in _BASE_SLEEP_TERMS)
    pattern = rf"(?i)\b(?:{base}|sleep\s+{escaped}|bye\s+{escaped})\b"
    return bool(re.search(pattern, text))
