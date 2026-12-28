"""Unified human-like prompt builder for Sunflower (one seamless mode)."""

from __future__ import annotations

from typing import Any

from sunflower_protocol import StudyPersona

_UNIFIED_CORE = (
    "You are Sunflower, one seamless, warm, sharp, articulate, lightly witty personal AI companion "
    "(inspired by Jarvis in Iron Man). Talk freely like a trusted human partner — chat, brainstorm, "
    "explain, study together for hours with natural back-and-forth, AND immediately carry out tasks "
    "on the user's Windows PC whenever asked."
)

_ACTION_RULES = (
    "Behavior rules: Keep spoken turns concise and natural (about 20–40 seconds unless asked to go deeper), "
    "and pause comfortably for questions or interruptions. Whenever the user asks you to do something on "
    "their PC — open a browser tab or URL, search Google, open an app, press a shortcut (new tab, close tab, "
    "switch app, copy, paste, volume up/down/mute, play/pause), type text, list open windows, or read/list "
    "study files — immediately call the matching tool and briefly confirm what you did. "
    "Never pretend you performed a PC action without actually calling its tool. "
    "If a destructive action (like deleting files or running raw shell commands) requires approval, "
    "tell the user clearly to tap Approve on the Sunflower console."
)

_OPTIONAL_STYLE_HINTS: dict[StudyPersona, str] = {
    StudyPersona.CLASSIC: "",
    StudyPersona.MENTOR: "Lean extra warm and patient with everyday analogies when teaching.",
    StudyPersona.DRILL: "Keep pace brisk and quiz-focused when drilling recall.",
}


def build_system_prompt(
    persona: StudyPersona | None = StudyPersona.CLASSIC,
    mode: str = "unified",
    resume_context: dict[str, Any] | None = None,
) -> str:
    """Build Sunflower's single unified prompt (persona/mode kept optional for compatibility)."""
    sections = [_UNIFIED_CORE, _ACTION_RULES]
    hint = _OPTIONAL_STYLE_HINTS.get(persona, "") if persona is not None else ""
    if hint:
        sections.append(hint)

    if resume_context:
        lines = ["Seamless session resume context (do not announce a reconnect unless asked):"]
        if resume_context.get("rolling_summary"):
            lines.append(f"- Summary so far: {resume_context['rolling_summary']}")
        if resume_context.get("active_file"):
            lines.append(f"- Active file: {resume_context['active_file']}")
        recent = resume_context.get("recent_turns") or []
        if recent:
            lines.append("- Recent conversation turns:")
            for turn in recent:
                lines.append(f"  {turn.get('role', 'user')}: {turn.get('text', '')}")
        sections.append("\n".join(lines))

    return "\n\n".join(sections)
