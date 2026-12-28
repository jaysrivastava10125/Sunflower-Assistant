"""LiveKit Agents + Gemini Live entrypoint for Sunflower (1-2 hour Study & Assistant mode)."""

from __future__ import annotations

import os
import sys
from typing import Any, Literal

from dotenv import load_dotenv

from sunflower_protocol import StudyPersona
from sunflower_voice_brain.gemini_continuity import GeminiLiveConfigBuilder
from sunflower_voice_brain.persona import build_system_prompt

REQUIRED_LIVE_ENV = (
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "GEMINI_API_KEY",
)

DEFAULT_GEMINI_LIVE_MODEL = "gemini-2.5-flash-native-audio-preview-09-25"
DEFAULT_VOICE_NAME = "Puck"
DEFAULT_TOOL_NAMES = (
    "list_study_files",
    "read_study_file",
    "get_clipboard",
    "set_clipboard",
    "open_app",
)


def check_live_env() -> list[str]:
    return [key for key in REQUIRED_LIVE_ENV if not os.getenv(key, "").strip()]


def build_realtime_session_spec(
    persona: StudyPersona = StudyPersona.CLASSIC,
    mode: Literal["assistant", "study"] = "study",
    resume_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a validated, provider-ready spec for Sunflower's live voice session."""
    model = os.getenv("GEMINI_LIVE_MODEL", DEFAULT_GEMINI_LIVE_MODEL).strip() or DEFAULT_GEMINI_LIVE_MODEL
    voice = os.getenv("SUNFLOWER_VOICE", DEFAULT_VOICE_NAME).strip() or DEFAULT_VOICE_NAME
    instructions = build_system_prompt(persona=persona, mode=mode, resume_context=resume_context)
    resume_handle = (resume_context or {}).get("last_resumption_handle")
    live_config = GeminiLiveConfigBuilder(model=model).build(
        system_prompt=instructions,
        resume_handle=resume_handle,
    )
    return {
        "model": model,
        "voice": voice,
        "instructions": instructions,
        "enable_barge_in": True,
        "enable_affective_dialog": True,
        "transcribe_text_only": True,
        "live_config": live_config,
        "tool_names": list(DEFAULT_TOOL_NAMES),
    }


def create_livekit_server(
    persona: StudyPersona = StudyPersona.CLASSIC,
    mode: Literal["assistant", "study"] = "study",
):
    """Build the real livekit-agents AgentServer wired to Gemini Live and Sunflower tools."""
    import httpx
    from google.genai import types
    from livekit import agents
    from livekit.agents import Agent, AgentServer, AgentSession, function_tool
    from livekit.plugins.google import realtime

    from sunflower_voice_brain.live_tools import SunflowerLiveToolkit

    agent_url = os.getenv("SUNFLOWER_WINDOWS_AGENT_URL", "http://127.0.0.1:8001")
    spec = build_realtime_session_spec(persona=persona, mode=mode)
    server = AgentServer()

    @server.rtc_session(agent_name="sunflower-voice")
    async def sunflower_session(ctx: agents.JobContext):
        client = httpx.AsyncClient(base_url=agent_url, timeout=15.0)
        toolkit = SunflowerLiveToolkit(agent_client=client, device_id="windows-local")

        @function_tool
        async def list_study_files(root: str = "") -> dict[str, Any]:
            """List study files inside Sunflower's allowed Windows study folders."""
            return await toolkit.list_study_files(root)

        @function_tool
        async def read_study_file(path: str) -> dict[str, Any]:
            """Read a text or Markdown study file inside allowed folders."""
            return await toolkit.read_study_file(path)

        @function_tool
        async def get_clipboard() -> dict[str, Any]:
            """Read text currently on the Windows clipboard."""
            return await toolkit.get_clipboard()

        @function_tool
        async def set_clipboard(text: str) -> dict[str, Any]:
            """Queue setting clipboard text on Windows (requires user approval)."""
            return await toolkit.set_clipboard(text)

        @function_tool
        async def open_app(app_name: str) -> dict[str, Any]:
            """Queue opening an allowlisted app like notepad or vscode (requires approval)."""
            return await toolkit.open_app(app_name)

        llm = realtime.RealtimeModel(
            model=spec["model"],
            voice=spec["voice"],
            instructions=spec["instructions"],
            api_key=os.getenv("GEMINI_API_KEY", ""),
            enable_affective_dialog=True,
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            session_resumption=types.SessionResumptionConfig(),
        )
        session = AgentSession(llm=llm)
        agent = Agent(
            instructions=spec["instructions"],
            tools=[
                list_study_files,
                read_study_file,
                get_clipboard,
                set_clipboard,
                open_app,
            ],
        )
        await session.start(room=ctx.room, agent=agent)
        await session.generate_reply(
            instructions="Greet the user warmly as Sunflower in one short natural sentence and ask what you are working on or studying today."
        )

    return server


def main() -> int:
    load_dotenv()
    missing = check_live_env()
    if missing:
        print("Sunflower Voice Brain cannot start in live mode yet.")
        print("Missing required environment variables:")
        for key in missing:
            print(f"  - {key}")
        print("\nAdd these values to D:\\idea format\\.env and re-run:")
        print("  & 'D:\\idea format\\.venv\\Scripts\\python.exe' -m sunflower_voice_brain.agent dev")
        return 1

    from livekit import agents

    persona_env = os.getenv("SUNFLOWER_DEFAULT_PERSONA", "classic")
    mode_env = os.getenv("SUNFLOWER_DEFAULT_MODE", "study")
    persona = StudyPersona(persona_env) if persona_env in StudyPersona._value2member_map_ else StudyPersona.CLASSIC
    mode: Literal["assistant", "study"] = "assistant" if mode_env == "assistant" else "study"
    agents.cli.run_app(create_livekit_server(persona=persona, mode=mode))
    return 0


if __name__ == "__main__":
    sys.exit(main())
