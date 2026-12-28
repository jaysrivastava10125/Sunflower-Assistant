"""LiveKit Agents + Gemini Live entrypoint for unified Sunflower (full PC control except delete)."""

from __future__ import annotations

import os
import sys
import time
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

# Benchmarked on live key: gemini-3.1-flash-live-preview connects in ~307ms (3x faster than
# gemini-live-1 / gemini-4-live) and supports both tool calling and thinking_level=LOW.
DEFAULT_GEMINI_LIVE_MODEL = "gemini-3.1-flash-live-preview"
LIVE_MODEL_FALLBACKS = (
    "gemini-3.1-flash-live-preview",
    "gemini-4-live",
    "gemini-live-1",
)
_LIVE_MODEL_COOLDOWN: dict[str, float] = {}
_LIVE_COOLDOWN_SECONDS = 180.0


def mark_live_model_failed(model_name: str, cooldown_s: float = _LIVE_COOLDOWN_SECONDS) -> None:
    _LIVE_MODEL_COOLDOWN[model_name] = time.monotonic() + cooldown_s


def reset_live_model_cooldowns() -> None:
    _LIVE_MODEL_COOLDOWN.clear()


def pick_live_model(preferred: str) -> str:
    """Pick preferred Gemini Live model, or the fastest fallback not in quota cooldown."""
    now = time.monotonic()
    candidates = [preferred, *[m for m in LIVE_MODEL_FALLBACKS if m != preferred]]
    for model in candidates:
        if model and now >= _LIVE_MODEL_COOLDOWN.get(model, 0.0):
            return model
    return preferred or DEFAULT_GEMINI_LIVE_MODEL


def _supports_thinking_level(model_name: str) -> bool:
    # Measured: gemini-4-live skips tool calls when thinking_level=LOW is forced; gemini-3.8-live rejects it.
    return not model_name.startswith(("gemini-4-live", "gemini-3.8-live"))
DEFAULT_VOICE_NAME = "Puck"
DEFAULT_TOOL_NAMES = (
    "open_url",
    "search_web",
    "open_app",
    "focus_window",
    "press_hotkey",
    "type_text",
    "run_shell",
    "list_windows",
    "desktop_elements",
    "desktop_click",
    "desktop_type",
    "point_screen",
    "read_screen",
    "click_screen",
    "list_study_files",
    "read_study_file",
    "get_clipboard",
    "set_clipboard",
    "get_system_info",
    "go_to_sleep",
)


def check_live_env() -> list[str]:
    return [key for key in REQUIRED_LIVE_ENV if not os.getenv(key, "").strip()]


def should_skip_greeting(initial_command: str = "", *, warm_standby: bool = False) -> bool:
    """Skip the spoken 'Yes?' greeting when a command is already queued or link is pre-warmed."""
    return bool(warm_standby or (initial_command or "").strip())


def build_realtime_session_spec(
    persona: Any = None,
    mode: str = "unified",
    resume_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a validated, provider-ready spec for Sunflower's unified voice session."""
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
        "thinking_level": "LOW",
        "silence_duration_ms": 250,
        "end_of_speech_sensitivity": "HIGH",
        "transcribe_text_only": True,
        "live_config": live_config,
        "tool_names": list(DEFAULT_TOOL_NAMES),
    }


def create_livekit_server():
    """Build the livekit-agents AgentServer wired to Gemini Live with thinking_level=LOW for tool calls."""
    import httpx
    from google.genai import types
    from livekit import agents
    from livekit.agents import Agent, AgentServer, AgentSession, function_tool
    from livekit.plugins.google import realtime

    from sunflower_voice_brain.live_tools import SunflowerLiveToolkit

    agent_url = os.getenv("SUNFLOWER_WINDOWS_AGENT_URL", "http://127.0.0.1:8001")
    spec = build_realtime_session_spec()
    # Keep 1 pre-warmed idle worker ready so waking up skips the ~2.3s cold-start delay.
    server = AgentServer(num_idle_processes=1, log_level="INFO")
    shared_http = httpx.AsyncClient(
        base_url=agent_url,
        timeout=30.0,
        limits=httpx.Limits(max_keepalive_connections=8, max_connections=16),
    )

    # Pre-warm modules on worker startup to prevent the ~215ms event-loop block on first wake.
    _ = (realtime.RealtimeModel, SunflowerLiveToolkit, types.RealtimeInputConfig)

    @server.rtc_session(agent_name="sunflower-voice")
    async def sunflower_session(ctx: agents.JobContext):
        import asyncio
        import json

        active_model = pick_live_model(spec["model"])
        toolkit = SunflowerLiveToolkit(agent_client=shared_http, device_id="windows-local")

        @function_tool
        async def open_url(url: str, browser: str = "") -> dict[str, Any]:
            """Open a website URL in a new tab on Windows. Pass browser='brave', 'chrome', or 'edge' to target that browser specifically."""
            return await toolkit.open_url(url, browser=browser)

        @function_tool
        async def search_web(query: str, browser: str = "") -> dict[str, Any]:
            """Search Google in a new tab on Windows. Pass browser='brave', 'chrome', or 'edge' to target that browser specifically."""
            return await toolkit.search_web(query, browser=browser)

        @function_tool
        async def open_app(app_name: str) -> dict[str, Any]:
            """Launch an app on Windows (brave, chrome, edge, firefox, browser, notepad, calc, calculator, paint, explorer, files, vscode, code, settings, taskmgr, spotify, vlc)."""
            return await toolkit.open_app(app_name)

        @function_tool
        async def focus_window(title: str) -> dict[str, Any]:
            """Bring an open visible Windows app window matching title substring (e.g. 'Brave', 'Chrome', 'Notepad') to the foreground."""
            return await toolkit.focus_window(title)

        @function_tool
        async def press_hotkey(name: str) -> dict[str, Any]:
            """Press a Windows keyboard shortcut or media key: new_tab, close_tab, reopen_tab, next_tab, prev_tab, refresh, address_bar, switch_app, close_window, minimize_all, copy, paste, undo, select_all, enter, escape, space, page_down, page_up, volume_up, volume_down, volume_mute, play_pause, next_track, prev_track."""
            return await toolkit.press_hotkey(name)

        @function_tool
        async def type_text(text: str) -> dict[str, Any]:
            """Type text into the currently focused window on Windows."""
            return await toolkit.type_text(text)

        @function_tool
        async def run_shell(command: str) -> dict[str, Any]:
            """Run a non-deleting PowerShell command on Windows to complete tasks (file deletion commands are strictly blocked)."""
            return await toolkit.run_shell(command)

        @function_tool
        async def list_windows() -> dict[str, Any]:
            """List currently open visible windows on Windows."""
            return await toolkit.list_windows()

        @function_tool
        async def desktop_elements(app: str = "", fresh: bool = False) -> dict[str, Any]:
            """FAST (0.1 s): List numbered clickable buttons, links, tabs, fields, and text in a Windows app or browser window. Prefer this BEFORE read_screen when clicking or typing!"""
            return await toolkit.desktop_elements(app=app, fresh=fresh)

        @function_tool
        async def desktop_click(
            id: int = 0, name: str = "", app: str = "", double: bool = False, right: bool = False
        ) -> dict[str, Any]:
            """FAST: Click a UI element by its #id from desktop_elements (preferred) or visible name."""
            return await toolkit.desktop_click(
                id=id if id > 0 else None, name=name, app=app, double=double, right=right
            )

        @function_tool
        async def desktop_type(
            text: str, id: int = 0, field: str = "", app: str = ""
        ) -> dict[str, Any]:
            """FAST: Type text into a field by #id or name (automatically refuses password fields)."""
            return await toolkit.desktop_type(
                text=text, id=id if id > 0 else None, field=field, app=app
            )

        @function_tool
        async def point_screen(target: str) -> dict[str, Any]:
            """Find an unlabeled icon or visual text on screen (local Windows OCR first, then numbered Set-of-Marks tags) and return its click coordinates."""
            return await toolkit.point_screen(target=target)

        @function_tool
        async def read_screen(question: str = "Describe what is currently on screen, key text, errors, and clickable targets with normalized (x, y) coordinates.") -> dict[str, Any]:
            """Capture and read the user's shared Windows screen carefully using fast Gemini Vision (returns text and normalized 0..1 coordinates for click_screen)."""
            return await toolkit.read_screen(question)

        @function_tool
        async def click_screen(x: float, y: float, button: str = "left", double: bool = False) -> dict[str, Any]:
            """Click at normalized coordinates (x, y) between 0.0 and 1.0 on the user's Windows screen (get coordinates from read_screen first)."""
            return await toolkit.click_screen(x=x, y=y, button=button, double=double)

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
            """Get basic OS and machine info from Windows."""
            return await toolkit.get_system_info()

        @function_tool
        async def go_to_sleep() -> dict[str, Any]:
            """Return Sunflower to 'Hey Sunflower' wake-word standby when the user says go to sleep, bye sunflower, or standby."""
            import json

            payload = json.dumps({"type": "sunflower.sleep"}).encode("utf-8")
            await ctx.room.local_participant.publish_data(payload, reliable=True)
            return {"ok": True, "status": "sleeping"}

        # Aggressive VAD (silence_duration_ms=250 + HIGH sensitivity) cuts ~300-550ms per reply.
        llm_kwargs: dict[str, Any] = {
            "model": active_model,
            "voice": spec["voice"],
            "instructions": spec["instructions"],
            "api_key": os.getenv("GEMINI_API_KEY", ""),
            "realtime_input_config": types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                    prefix_padding_ms=100,
                    silence_duration_ms=250,
                )
            ),
            "input_audio_transcription": types.AudioTranscriptionConfig(),
            "output_audio_transcription": types.AudioTranscriptionConfig(),
            "context_window_compression": types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            "session_resumption": types.SessionResumptionConfig(),
        }
        if _supports_thinking_level(active_model):
            llm_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=types.ThinkingLevel.LOW
            )
        llm = realtime.RealtimeModel(**llm_kwargs)
        session = AgentSession(llm=llm)
        retried_payload_sent = {"done": False}

        @session.on("error")
        def _on_session_error(ev: Any) -> None:
            err_text = str(getattr(ev, "error", ev) or "")
            low = err_text.lower()
            is_quota = any(k in low for k in ("1011", "quota", "429", "resource_exhausted", "billing"))
            if is_quota and not retried_payload_sent["done"]:
                retried_payload_sent["done"] = True
                mark_live_model_failed(active_model)
                next_model = pick_live_model(spec["model"])
                msg = (
                    f"{active_model} hit quota — switching automatically to {next_model}."
                    if next_model != active_model
                    else f"{active_model} hit Gemini API quota (1011)."
                )
                payload = json.dumps(
                    {
                        "type": "sunflower.retry_voice" if next_model != active_model else "sunflower.error",
                        "message": msg,
                        "model": next_model,
                    }
                ).encode("utf-8")
                asyncio.create_task(
                    ctx.room.local_participant.publish_data(payload, reliable=True)
                )
        agent = Agent(
            instructions=spec["instructions"],
            tools=[
                open_url,
                search_web,
                open_app,
                focus_window,
                press_hotkey,
                type_text,
                run_shell,
                list_windows,
                desktop_elements,
                desktop_click,
                desktop_type,
                point_screen,
                read_screen,
                click_screen,
                list_study_files,
                read_study_file,
                get_clipboard,
                set_clipboard,
                get_system_info,
                go_to_sleep,
            ],
        )
        await session.start(room=ctx.room, agent=agent)
        # Skip the spoken "Yes?" when a room starts with an initial command.
        room_meta = (ctx.room.metadata or "").lower()
        has_initial = "has_cmd=1" in room_meta
        if not should_skip_greeting("queued" if has_initial else ""):
            try:
                await session.generate_reply(
                    instructions="Say only 'Yes?' concisely and wait for the user's command."
                )
            except RuntimeError:
                pass

        @ctx.room.on("data_received")
        def _on_data(data_packet: Any) -> None:
            try:
                msg = json.loads(data_packet.data.decode("utf-8"))
            except Exception:
                return
            if msg.get("type") == "sunflower.wake_ping":
                cmd = str(msg.get("initial_command") or "").strip()

                async def _safe_reply() -> None:
                    try:
                        if cmd:
                            await session.generate_reply(user_input=cmd)
                        else:
                            await session.generate_reply(
                                instructions="Say only 'Yes?' concisely and wait for the user's command."
                            )
                    except RuntimeError:
                        pass

                asyncio.create_task(_safe_reply())

    return server


def main() -> int:
    load_dotenv()
    missing = check_live_env()
    if missing:
        print("Sunflower Voice Brain cannot start in live mode yet.")
        print("Missing required environment variables:")
        for key in missing:
            print(f"  - {key}")
        return 1

    from livekit import agents

    agents.cli.run_app(create_livekit_server())
    return 0


if __name__ == "__main__":
    sys.exit(main())
