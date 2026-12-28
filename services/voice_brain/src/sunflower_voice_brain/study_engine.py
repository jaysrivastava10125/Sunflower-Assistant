"""Study Mode state machine, audio cost meter, and Markdown notes exporter."""

from __future__ import annotations

from dataclasses import dataclass, field

from sunflower_protocol import StudyBeat, StudyCardPayload, StudyPersona

_BEAT_ORDER = [
    StudyBeat.KICKOFF,
    StudyBeat.EXPLAIN,
    StudyBeat.ASK,
    StudyBeat.CHECK,
    StudyBeat.PRACTICE,
    StudyBeat.WRAP_UP,
]


class AudioCostMeter:
    """Tracks speaking seconds (excluding locally gated silence) and estimates USD cost."""

    def __init__(
        self, in_rate_per_min: float = 0.005, out_rate_per_min: float = 0.018
    ) -> None:
        self._in_rate = in_rate_per_min
        self._out_rate = out_rate_per_min
        self.input_seconds: float = 0.0
        self.output_seconds: float = 0.0

    def record_input_seconds(self, seconds: float) -> None:
        if seconds > 0:
            self.input_seconds += seconds

    def record_output_seconds(self, seconds: float) -> None:
        if seconds > 0:
            self.output_seconds += seconds

    @property
    def estimated_cost_usd(self) -> float:
        return (self.input_seconds / 60.0) * self._in_rate + (
            self.output_seconds / 60.0
        ) * self._out_rate


@dataclass
class StudyEngine:
    topic: str
    persona: StudyPersona = StudyPersona.CLASSIC
    planned_minutes: int = 90
    summary_interval_seconds: int = 300
    current_beat: StudyBeat = StudyBeat.KICKOFF
    mastered_concepts: list[str] = field(default_factory=list)
    weak_spots: list[str] = field(default_factory=list)
    flashcards: list[tuple[str, str]] = field(default_factory=list)

    def advance_beat(self) -> StudyBeat:
        idx = _BEAT_ORDER.index(self.current_beat)
        if idx < len(_BEAT_ORDER) - 1:
            self.current_beat = _BEAT_ORDER[idx + 1]
        return self.current_beat

    def loop_to_explain(self) -> StudyBeat:
        self.current_beat = StudyBeat.EXPLAIN
        return self.current_beat

    def record_mastered(self, concept: str) -> None:
        if concept not in self.mastered_concepts:
            self.mastered_concepts.append(concept)

    def record_weak_spot(self, note: str) -> None:
        if note not in self.weak_spots:
            self.weak_spots.append(note)

    def add_flashcard(self, front: str, back: str) -> StudyCardPayload:
        self.flashcards.append((front, back))
        return StudyCardPayload(
            card_type="flashcard",
            title=front,
            body=back,
            metadata={"topic": self.topic},
        )

    def export_markdown(self, final_summary: str) -> str:
        lines = [
            f"# Sunflower Study Notes: {self.topic}",
            "",
            f"- **Persona:** `{self.persona.value}`",
            f"- **Planned Duration:** {self.planned_minutes} min",
            "",
            "## Summary",
            final_summary.strip() or "Session completed.",
            "",
            "## Mastered Concepts",
        ]
        if self.mastered_concepts:
            lines.extend(f"- {item}" for item in self.mastered_concepts)
        else:
            lines.append("- (none recorded)")

        lines.extend(["", "## Review Next (Weak Spots)"])
        if self.weak_spots:
            lines.extend(f"- {item}" for item in self.weak_spots)
        else:
            lines.append("- (none recorded)")

        lines.extend(["", "## Generated Flashcards"])
        if self.flashcards:
            for front, back in self.flashcards:
                lines.append(f"- **Q:** {front}")
                lines.append(f"  **A:** {back}")
        else:
            lines.append("- (none generated)")

        return "\n".join(lines) + "\n"
