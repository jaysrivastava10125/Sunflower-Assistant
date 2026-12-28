"""Study Mode persistence, rolling context recovery, and SM-2 flashcard scheduler."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from sunflower_control_api.orm import Concept, Flashcard, StudyMaterial, StudySession, StudyTurn
from sunflower_protocol import StudyBeat, StudyPersona


def sm2_schedule(
    ease_factor: float, interval_days: int, quality: int, now: datetime
) -> tuple[float, int, datetime]:
    """Compute next SM-2 (ease_factor, interval_days, due_at) for recall quality 0..5."""
    q = max(0, min(5, int(quality)))
    if q < 3:
        next_interval = 1
    elif interval_days <= 0:
        next_interval = 1
    elif interval_days == 1:
        next_interval = 6
    else:
        next_interval = round(interval_days * ease_factor)

    delta_ef = 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)
    next_ef = max(1.3, round(ease_factor + delta_ef, 4))
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return next_ef, next_interval, now + timedelta(days=next_interval)


class StudyRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def create_session(
        self,
        topic: str,
        persona: StudyPersona | str,
        planned_minutes: int = 60,
        active_file: str | None = None,
    ) -> StudySession:
        bounded_minutes = max(5, min(240, int(planned_minutes)))
        persona_val = persona.value if isinstance(persona, StudyPersona) else StudyPersona(persona).value
        session = StudySession(
            topic=topic.strip(),
            persona=persona_val,
            planned_minutes=bounded_minutes,
            status="active",
            current_beat=StudyBeat.KICKOFF.value,
            active_file=active_file,
        )
        self._db.add(session)
        self._db.commit()
        self._db.refresh(session)
        return session

    def get_session(self, session_id: str) -> StudySession | None:
        return self._db.get(StudySession, session_id)

    def list_sessions(self, limit: int = 20) -> list[StudySession]:
        stmt = select(StudySession).order_by(StudySession.started_at.desc()).limit(limit)
        return list(self._db.scalars(stmt))

    def list_turns(self, session_id: str) -> list[StudyTurn]:
        stmt = (
            select(StudyTurn)
            .where(StudyTurn.session_id == session_id)
            .order_by(StudyTurn.id.asc())
        )
        return list(self._db.scalars(stmt))

    def list_concepts(self) -> list[Concept]:
        stmt = select(Concept).order_by(Concept.last_reviewed_at.desc())
        return list(self._db.scalars(stmt))

    def list_flashcards(self) -> list[Flashcard]:
        stmt = select(Flashcard).order_by(Flashcard.due_at.asc())
        return list(self._db.scalars(stmt))

    def append_turn(
        self, session_id: str, role: str, text_transcript: str
    ) -> StudyTurn:
        turn = StudyTurn(
            session_id=session_id,
            role=role,
            text_transcript=text_transcript,
        )
        self._db.add(turn)
        self._db.commit()
        self._db.refresh(turn)
        return turn

    def update_checkpoint(
        self,
        session_id: str,
        rolling_summary: str,
        last_resumption_handle: str | None,
        current_beat: StudyBeat | str,
        active_file: str | None = None,
    ) -> StudySession:
        session = self._db.get(StudySession, session_id)
        if session is None:
            raise LookupError(f"StudySession {session_id} not found")
        session.rolling_summary = rolling_summary
        session.last_resumption_handle = last_resumption_handle
        session.current_beat = (
            current_beat.value if isinstance(current_beat, StudyBeat) else StudyBeat(current_beat).value
        )
        if active_file is not None:
            session.active_file = active_file
        self._db.commit()
        self._db.refresh(session)
        return session

    def get_resume_context(
        self, session_id: str, max_turns: int = 15
    ) -> dict[str, Any]:
        session = self._db.get(StudySession, session_id)
        if session is None:
            raise LookupError(f"StudySession {session_id} not found")
        stmt = (
            select(StudyTurn)
            .where(StudyTurn.session_id == session_id)
            .order_by(StudyTurn.id.desc())
            .limit(max_turns)
        )
        turns_desc = list(self._db.scalars(stmt))
        turns_desc.reverse()
        return {
            "session_id": session.id,
            "topic": session.topic,
            "persona": session.persona,
            "rolling_summary": session.rolling_summary,
            "last_resumption_handle": session.last_resumption_handle,
            "current_beat": session.current_beat,
            "active_file": session.active_file,
            "recent_turns": [
                {"role": t.role, "text": t.text_transcript} for t in turns_desc
            ],
        }

    def upsert_concept(
        self,
        subject: str,
        title: str,
        mastery_score: int,
        weak_notes: str = "",
    ) -> Concept:
        stmt = select(Concept).where(Concept.subject == subject, Concept.title == title)
        existing = self._db.scalars(stmt).first()
        score = max(0, min(100, int(mastery_score)))
        now = datetime.now(UTC)
        if existing is not None:
            existing.mastery_score = score
            if weak_notes:
                existing.weak_notes = weak_notes
            existing.last_reviewed_at = now
            self._db.commit()
            self._db.refresh(existing)
            return existing
        concept = Concept(
            subject=subject,
            title=title,
            mastery_score=score,
            weak_notes=weak_notes,
            last_reviewed_at=now,
        )
        self._db.add(concept)
        self._db.commit()
        self._db.refresh(concept)
        return concept

    def add_flashcard(self, concept_id: str, front: str, back: str) -> Flashcard:
        card = Flashcard(
            concept_id=concept_id,
            front=front,
            back=back,
            ease_factor=2.5,
            interval_days=0,
            due_at=datetime.now(UTC),
        )
        self._db.add(card)
        self._db.commit()
        self._db.refresh(card)
        return card

    def review_flashcard(
        self, card_id: str, quality: int, now: datetime | None = None
    ) -> Flashcard:
        card = self._db.get(Flashcard, card_id)
        if card is None:
            raise LookupError(f"Flashcard {card_id} not found")
        current = now or datetime.now(UTC)
        ef, interval, due = sm2_schedule(card.ease_factor, card.interval_days, quality, current)
        card.ease_factor = ef
        card.interval_days = interval
        card.due_at = due
        self._db.commit()
        self._db.refresh(card)
        return card

    def list_due_flashcards(self, now: datetime | None = None) -> list[Flashcard]:
        cutoff = now or datetime.now(UTC)
        stmt = (
            select(Flashcard)
            .where(Flashcard.due_at <= cutoff)
            .order_by(Flashcard.due_at.asc())
        )
        return list(self._db.scalars(stmt))

    def complete_session(self, session_id: str, final_summary: str) -> StudySession:
        session = self._db.get(StudySession, session_id)
        if session is None:
            raise LookupError(f"StudySession {session_id} not found")
        session.status = "completed"
        session.current_beat = StudyBeat.WRAP_UP.value
        session.final_summary = final_summary
        session.rolling_summary = final_summary
        session.ended_at = datetime.now(UTC)
        self._db.commit()
        self._db.refresh(session)
        return session

    def add_material_chunks(
        self,
        title: str,
        file_path: str,
        chunks: list[str],
        source_device: str = "windows",
    ) -> list[StudyMaterial]:
        rows = [
            StudyMaterial(
                title=title.strip(),
                source_device=source_device,
                file_path=file_path,
                chunk_text=chunk,
            )
            for chunk in chunks
            if chunk.strip()
        ]
        self._db.add_all(rows)
        self._db.commit()
        for row in rows:
            self._db.refresh(row)
        return rows

    def search_materials(self, query: str, limit: int = 5) -> list[StudyMaterial]:
        terms = [t.lower() for t in query.split() if len(t) >= 2]
        if not terms:
            return []
        all_rows = list(self._db.scalars(select(StudyMaterial)))
        scored: list[tuple[int, StudyMaterial]] = []
        for row in all_rows:
            hay = f"{row.title} {row.chunk_text}".lower()
            score = sum(hay.count(term) for term in terms)
            if score > 0:
                scored.append((score, row))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [row for _, row in scored[: max(1, limit)]]
