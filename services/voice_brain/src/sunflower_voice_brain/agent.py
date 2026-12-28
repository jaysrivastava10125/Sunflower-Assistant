"""LiveKit Agents + Gemini Live entrypoint for unified Sunflower (talk freely + control PC)."""

from __future__ import annotations

import os
import sys
from typing import Any

from dotenv import load_dotenv

from sunflower_voice_brain.gemini_continuity import GeminiLiveConfigBuilder
from sunflower_voice_brain.persona import build_system_prompt

REQUIRED_LIVE_ENV = (
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "GEMINI_API_KEY",
)

DEFAULT_GEMINI_LIVE_MODEL = "gemini-live-1"
DEFAULT_VOICE_NAME = "Puck"
DEFAULT_TOOL_NAMES = (
    "open_url",
    "search_web",
    "open_app",
    "press_hotkey",
    "type_text",
    "list_windows",
    "list_study_files",
    "read_study_file",
    "get_clipboard",
    "set_clipboard",
    "get_system_info",
)


def check_live_env() -> list[str]:
    return [key for key in REQUIRED_LIVE_ENV if not os.getenv(key, "").strip()]


def build_realtime_session_spec(
    persona: Any = None,
    mode: str = "unified",
    resume_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a validated, provider-ready spec for Sunflower's single unified voice session."""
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


def create_livekit_server():
    """Build the livekit-agents AgentServer wired to Gemini Live and unified PC voice tools."""
    import httpx
    from google.genai import types
    from livekit import agents
    from livekit.agents import Agent, AgentServer, AgentSession, function_tool
    from livekit.plugins.google import realtime

    from sunflower_voice_brain.live_tools import SunflowerLiveToolkit

    agent_url = os.getenv("SUNFLOWER_WINDOWS_AGENT_URL", "http://127.0.0.1:8001")
    spec = build_realtime_session_spec()
    server = AgentServer()

    @server.rtc_session(agent_name="sunflower-voice")
    async def sunflower_session(ctx: agents.JobContext):
        client = httpx.AsyncClient(base_url=agent_url, timeout=15.0)
        toolkit = SunflowerLiveToolkit(agent_client=client, device_id="windows-local")

        @function_tool
        async def open_url(url: str) -> dict[str, Any]:
            """Open a website URL in a new browser tab on the user's Windows PC (e.g. youtube.com, github.com)."""
            return await toolkit.open_url(url)

        @function_tool
        async def search_web(query: str) -> dict[str, Any]:
            """Open a Google search tab on the user's Windows PC for the given query."""
            return await toolkit.search_web(query)

        @function_tool
        async def open_app(app_name: str) -> dict[str, Any]:
            """Open an app on Windows (notepad, calc, calculator, paint, explorer, files, vscode, code, chrome, edge, browser, settings)."""
            return await toolkit.open_app(app_name)

        @function_tool
        async def press_hotkey(name: str) -> dict[str, Any]:
            """Press a Windows keyboard shortcut or media key: new_tab, close_tab, reopen_tab, next_tab, prev_tab, refresh, address_bar, switch_app, close_window, minimize_all, copy, paste, undo, select_all, enter, escape, space, page_down, page_up, volume_up, volume_down, volume_mute, play_pause, next_track, prev_track."""
            return await toolkit.press_hotkey(name)

        @function_tool
        async def type_text(text: str) -> dict[str, Any]:
            """Type text into the currently focused window on the user's Windows PC."""
            return await toolkit.type_text(text)

        @function_tool
        async def list_windows() -> dict[str, Any]:
            """List currently open visible windows on the user's Windows PC."""
            return await toolkit.list_windows()

        @function_tool
        async def list_study_files(root: str = "") -> dict[str, Any]:
            """List files inside Sunflower's allowed Windows folders."""
            return await toolkit.list_study_files(root)

        @function_tool
        async def read_study_file(path: str) -> dict[str, Any]:
            """Read a text or Markdown file inside allowed Windows folders."""
            return await toolkit.read_study_file(path)

        @function_tool
        async def get_clipboard() -> dict[str, Any]:
            """Read text currently on the Windows clipboard."""
            return await toolkit.get_clipboard()

        @function_tool
        async def set_clipboard(text: str) -> dict[str, Any]:
            """Set text on the Windows clipboard."""
            return await toolkit.set_clipboard(text)

        @function_tool
        async def get_system_info() -> dict[str, Any]:
            """Get basic OS and machine info from the user's Windows PC."""
            return await toolkit.get_system_info()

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
                open_url,
                search_web,
                open_app,
                press_hotkey,
                type_text,
                list_windows,
                list_study_files,
                read_study_file,
                get_clipboard,
                set_clipboard,
                get_system_info,
            ],
        )
        await session.start(room=ctx.room, agent=agent)
        await session.generate_reply(
            instructions="Greet the user warmly as Sunflower in one short natural sentence — let them know you can chat, learn together, or handle tasks on their PC right away."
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

    agents.cli.run_app(create_livekit_server())
    return 0


if __name__ == "__main__":
    sys.exit(main())
