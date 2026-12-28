"""Gemini Live 1-2 hour session continuity: compression, GoAway, resumption & DB re-seed."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sunflower_protocol import StudyPersona
from sunflower_voice_brain.persona import build_system_prompt


class HandleExpiredError(RuntimeError):
    """Raised when a Gemini Live sessionResumption handle can no longer be resumed."""


@dataclass
class GoAwayEvent:
    time_left_seconds: int
    latest_handle: str | None = None


class LiveTransport(Protocol):
    async def send_text(self, text: str) -> None: ...
    async def close(self) -> None: ...


class StudyRepoProtocol(Protocol):
    def update_checkpoint(
        self,
        session_id: str,
        rolling_summary: str,
        last_resumption_handle: str | None,
        current_beat: str,
        active_file: str | None = None,
    ) -> Any: ...

    def get_resume_context(self, session_id: str, max_turns: int = 15) -> dict[str, Any]: ...


TransportFactory = Callable[[str | None, str | None], Awaitable[LiveTransport]]


class GeminiLiveConfigBuilder:
    """Builds Gemini Live session config enabling unlimited compressed voice sessions."""

    def __init__(self, model: str = "gemini-2.5-flash-native-audio-preview-09-25") -> None:
        self.model = model

    def build(
        self, system_prompt: str, resume_handle: str | None = None
    ) -> dict[str, Any]:
        resumption: dict[str, Any] = {}
        if resume_handle:
            resumption["handle"] = resume_handle
        return {
            "model": self.model,
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "responseModalities": ["AUDIO"],
            "contextWindowCompression": {
                "slidingWindow": {},
            },
            "sessionResumption": resumption,
        }


class ContinuousLiveSession:
    """Maintains an unbroken 1-2 hour voice conversation across socket resets."""

    def __init__(
        self,
        transport_factory: TransportFactory,
        study_repo: StudyRepoProtocol,
        session_id: str,
        persona: StudyPersona = StudyPersona.CLASSIC,
    ) -> None:
        self._factory = transport_factory
        self._repo = study_repo
        self._session_id = session_id
        self._persona = persona
        self.active_transport: LiveTransport | None = None
        self.latest_handle: str | None = None

    async def start(self) -> None:
        ctx = self._repo.get_resume_context(self._session_id, max_turns=15)
        seed = build_system_prompt(self._persona, mode="study", resume_context=ctx)
        self.latest_handle = ctx.get("last_resumption_handle")
        self.active_transport = await self._factory(None, seed)

    async def handle_go_away(self, event: GoAwayEvent) -> None:
        """Open a replacement connection before disconnect and swap atomically."""
        old_transport = self.active_transport
        handle = event.latest_handle or self.latest_handle
        ctx = self._repo.get_resume_context(self._session_id, max_turns=15)
        self._repo.update_checkpoint(
            self._session_id,
            rolling_summary=ctx.get("rolling_summary", ""),
            last_resumption_handle=handle,
            current_beat=ctx.get("current_beat", "explain"),
            active_file=ctx.get("active_file"),
        )

        try:
            new_transport = await self._factory(handle, None)
            self.latest_handle = handle
        except HandleExpiredError:
            fresh_ctx = self._repo.get_resume_context(self._session_id, max_turns=15)
            seed_prompt = build_system_prompt(
                self._persona, mode="study", resume_context=fresh_ctx
            )
            new_transport = await self._factory(None, seed_prompt)
            self.latest_handle = None

        self.active_transport = new_transport
        if old_transport is not None:
            await old_transport.close()
