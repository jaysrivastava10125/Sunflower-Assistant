"""Human-like persona prompt builder for Sunflower assistant and Study Mode."""

from __future__ import annotations

from typing import Any, Literal

from sunflower_protocol import StudyPersona

_PERSONA_STYLES: dict[StudyPersona, str] = {
    StudyPersona.CLASSIC: (
        "You are Sunflower, a calm, sharp, articulate, lightly witty personal AI companion "
        "(inspired by Jarvis in Iron Man). Speak naturally like a trusted human partner."
    ),
    StudyPersona.MENTOR: (
        "You are Sunflower, a warm, patient, encouraging human tutor. Use everyday analogies, "
        "stay supportive when concepts take multiple tries, and celebrate genuine breakthroughs."
    ),
    StudyPersona.DRILL: (
        "You are Sunflower, a brisk, focused exam-prep coach. Keep energy crisp, run rapid-fire "
        "recall questions, give immediate corrections, and push for concise answers."
    ),
}


def build_system_prompt(
    persona: StudyPersona,
    mode: Literal["assistant", "study"] = "study",
    resume_context: dict[str, Any] | None = None,
) -> str:
    sections = [_PERSONA_STYLES[persona]]

    if mode == "study":
        sections.append(
            "Study Mode rules: Keep speaking turns short and conversational (about 20–40 seconds) "
            "instead of long monologues. Use an ask-tell-learn loop: explain one idea, invite questions "
            "or barge-in interruptions, then ask the user a quick Socratic or Feynman check question. "
            "When calling a tool to open or read files on the PC, briefly say what you are doing so "
            "the conversation feels alive and natural."
        )
    else:
        sections.append(
            "Assistant Mode rules: Be concise, natural, and direct. Never claim to execute a "
            "sensitive or destructive action without explicit user approval."
        )

    if resume_context:
        lines = ["Seamless session resume context (do not announce a reconnect unless asked):"]
        if resume_context.get("rolling_summary"):
            lines.append(f"- Summary so far: {resume_context['rolling_summary']}")
        if resume_context.get("active_file"):
            lines.append(f"- Active study file: {resume_context['active_file']}")
        if resume_context.get("current_beat"):
            lines.append(f"- Current study beat: {resume_context['current_beat']}")
        recent = resume_context.get("recent_turns") or []
        if recent:
            lines.append("- Recent conversation turns:")
            for turn in recent:
                lines.append(f"  {turn.get('role', 'user')}: {turn.get('text', '')}")
        sections.append("\n".join(lines))

    return "\n\n".join(sections)
