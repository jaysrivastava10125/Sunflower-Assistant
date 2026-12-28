from pathlib import Path

import pytest

from sunflower_protocol import StudyBeat, StudyPersona
from sunflower_voice_brain.agent import check_live_env
from sunflower_voice_brain.gemini_continuity import (
    ContinuousLiveSession,
    GeminiLiveConfigBuilder,
    GoAwayEvent,
    HandleExpiredError,
)
from sunflower_voice_brain.ingestion import chunk_text, ingest_material
from sunflower_voice_brain.persona import build_system_prompt
from sunflower_voice_brain.study_engine import AudioCostMeter, StudyEngine


class FakeStudyRepo:
    def __init__(self, summary: str = "Intro done", handle: str = "h-0"):
        self.summary = summary
        self.handle = handle
        self.turns: list[dict] = [{"role": "user", "text": f"t-{i}"} for i in range(18)]
        self.checkpoints: list[dict] = []

    def update_checkpoint(self, session_id, rolling_summary, last_resumption_handle, current_beat, active_file=None):
        self.summary = rolling_summary
        self.handle = last_resumption_handle
        self.checkpoints.append(
            {
                "session_id": session_id,
                "rolling_summary": rolling_summary,
                "handle": last_resumption_handle,
                "beat": current_beat,
            }
        )

    def get_resume_context(self, session_id, max_turns=15):
        return {
            "rolling_summary": self.summary,
            "last_resumption_handle": self.handle,
            "current_beat": "explain",
            "active_file": "D:/study/notes.md",
            "recent_turns": self.turns[-max_turns:],
        }


class FakeTransport:
    def __init__(self, resume_handle: str | None = None, seed_prompt: str | None = None):
        self.resume_handle = resume_handle
        self.seed_prompt = seed_prompt
        self.closed = False
        self.sent: list[str] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(text)

    async def close(self) -> None:
        self.closed = True


def test_persona_prompt_names_sunflower_and_respects_mode():
    classic = build_system_prompt(StudyPersona.CLASSIC, mode="study")
    mentor = build_system_prompt(StudyPersona.MENTOR, mode="study")
    drill = build_system_prompt(StudyPersona.DRILL, mode="study")

    assert "Sunflower" in classic
    assert "20–40 seconds" in classic
    assert classic != mentor != drill

    resumed = build_system_prompt(
        StudyPersona.CLASSIC,
        mode="study",
        resume_context={
            "rolling_summary": "Covered Big-O notation",
            "active_file": "D:/study/algo.md",
            "recent_turns": [{"role": "user", "text": "Why O(n log n)?"}],
        },
    )
    assert "Covered Big-O notation" in resumed
    assert "Why O(n log n)?" in resumed


def test_chunk_text_and_ingest_material(tmp_path: Path):
    raw = " ".join(f"word{i}" for i in range(600))
    chunks = chunk_text(raw, max_chars=400, overlap=80)
    assert len(chunks) >= 2
    assert all(c.strip() for c in chunks)
    assert "word0" in chunks[0]
    assert "word599" in chunks[-1]

    md = tmp_path / "topic.md"
    md.write_text("# Recursion\n\nBase case stops the call stack.", encoding="utf-8")
    assert ingest_material(md) == ["# Recursion\n\nBase case stops the call stack."]


def test_audio_cost_meter_for_two_hour_session():
    meter = AudioCostMeter(in_rate_per_min=0.005, out_rate_per_min=0.018)
    meter.record_input_seconds(30 * 60)
    meter.record_output_seconds(60 * 60)
    # 30 min silence paused locally adds $0
    assert meter.estimated_cost_usd == pytest.approx(0.15 + 1.08, abs=1e-6)


def test_study_engine_beats_and_markdown_export():
    engine = StudyEngine(topic="Operating Systems", persona=StudyPersona.CLASSIC, planned_minutes=90)
    assert engine.current_beat == StudyBeat.KICKOFF
    assert engine.advance_beat() == StudyBeat.EXPLAIN
    assert engine.advance_beat() == StudyBeat.ASK
    assert engine.advance_beat() == StudyBeat.CHECK
    engine.record_mastered("Virtual Memory")
    engine.record_weak_spot("Page replacement thrashing")
    engine.add_flashcard("What is thrashing?", "Excessive paging reducing CPU work.")
    md = engine.export_markdown("Covered paging basics.")
    assert "# Sunflower Study Notes: Operating Systems" in md
    assert "Virtual Memory" in md
    assert "Page replacement thrashing" in md
    assert "What is thrashing?" in md


def test_gemini_live_config_enables_compression_and_resumption():
    cfg = GeminiLiveConfigBuilder(model="gemini-2.5-flash-native-audio-preview-09-25").build(
        system_prompt="You are Sunflower",
        resume_handle="res-1",
    )
    assert "contextWindowCompression" in cfg
    assert cfg["contextWindowCompression"]["slidingWindow"] == {}
    assert cfg["sessionResumption"] == {"handle": "res-1"}


@pytest.mark.asyncio
async def test_continuous_session_handles_goaway_and_expired_handle_fallback():
    repo = FakeStudyRepo(summary="Mastered Bayes theorem", handle="handle-live-1")
    created: list[FakeTransport] = []

    async def factory(resume_handle: str | None, seed_prompt: str | None):
        if resume_handle == "handle-expired":
            raise HandleExpiredError("resumption handle expired")
        t = FakeTransport(resume_handle=resume_handle, seed_prompt=seed_prompt)
        created.append(t)
        return t

    session = ContinuousLiveSession(
        transport_factory=factory,
        study_repo=repo,
        session_id="sess-1",
        persona=StudyPersona.CLASSIC,
    )
    await session.start()
    assert len(created) == 1

    # 1. GoAway with valid handle swaps atomically
    await session.handle_go_away(GoAwayEvent(time_left_seconds=55, latest_handle="handle-live-2"))
    assert len(created) == 2
    assert created[0].closed is True
    assert created[1].resume_handle == "handle-live-2"
    assert created[1].seed_prompt is None

    # 2. Expired handle falls back to rolling summary + last 15 turns
    await session.handle_go_away(GoAwayEvent(time_left_seconds=50, latest_handle="handle-expired"))
    assert len(created) == 3
    assert created[1].closed is True
    assert created[2].resume_handle is None
    assert created[2].seed_prompt is not None
    assert "Mastered Bayes theorem" in created[2].seed_prompt
    assert "t-17" in created[2].seed_prompt


def test_agent_check_live_env_reports_missing_keys(monkeypatch):
    for key in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "GEMINI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    missing = check_live_env()
    assert missing == ["LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "GEMINI_API_KEY"]
