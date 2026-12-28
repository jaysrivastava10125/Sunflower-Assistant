"""Wake-phrase ("Hey Sunflower") and sleep-phrase matching helpers."""

from __future__ import annotations

import re

_WAKE_PATTERN = re.compile(
    r"(?i)(?:^|\b)(?:hey|hi|ok|okay)\s*[,!]?\s*sun\s*flower\b[,!.:;\s]*|हे\s*सन\s*फ्लावर[,!.:;\s]*"
)

_SLEEP_PATTERN = re.compile(
    r"(?i)\b(?:go to sleep|sleep sunflower|bye sunflower|stop listening|standby(?: mode)?)\b"
)


def match_wake_phrase(text: str) -> tuple[bool, str]:
    """Return (matched, trailing_command) when text contains 'Hey Sunflower'."""
    if not text or not text.strip():
        return False, ""
    match = _WAKE_PATTERN.search(text)
    if not match:
        return False, ""
    trailing = text[match.end() :].strip(" ,.!?:;")
    return True, trailing


def is_sleep_phrase(text: str) -> bool:
    """Return True when text asks Sunflower to return to wake-word standby."""
    if not text or not text.strip():
        return False
    return bool(_SLEEP_PATTERN.search(text))
