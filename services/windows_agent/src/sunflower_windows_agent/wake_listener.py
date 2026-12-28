"""Offline local Windows 'Hey {room name}' wake-word listener (Vosk + sounddevice).

Runs natively on the Windows microphone so wake-word detection works in ANY browser
(Brave, Chrome, Edge, Firefox) and even when the browser window is minimized —
zero cloud audio cost and zero speech sent to AI before the wake phrase.
"""

from __future__ import annotations

import json
import math
import queue
import re
import struct
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_VOSK_MODEL_PATH = Path(r"D:\sunflower-tools\models\vosk-model-small-en-us-0.15")


def normalize_wake_name(room_name: str | None) -> str:
    """Convert a room name (e.g. 'Study_Room-2') into a clean spoken phrase ('study room 2')."""
    raw = (room_name or "").strip().lower()
    if not raw:
        return "sunflower"
    cleaned = re.sub(r"[-_]+", " ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "sunflower"


def build_wake_grammar(wake_name: str = "sunflower") -> list[str]:
    """Build a strict Vosk restricted grammar requiring 'hey {wake_name}'."""
    norm = normalize_wake_name(wake_name)
    phrases = [f"hey {norm}"]
    if norm == "sunflower":
        phrases.append("hey sun flower")
    phrases.append("[unk]")
    return phrases


def matches_local_wake(text: str, wake_name: str = "sunflower") -> bool:
    """Return True strictly when Vosk recognized 'hey {wake_name}' (never '[unk]' or bare name)."""
    matched, _ = parse_wake_and_command(text, wake_name=wake_name)
    return matched


def parse_wake_and_command(text: str, wake_name: str = "sunflower") -> tuple[bool, str]:
    """Match 'hey {wake_name}' strictly and return (matched, trailing_command)."""
    if not text:
        return (False, "")
    norm = normalize_wake_name(wake_name)
    escaped = re.escape(norm)
    if norm == "sunflower":
        pattern = rf"(?i)\bhey\s+(?:{escaped}|sun\s*flower)\b[,\s.:!?-]*(.*)$"
    else:
        pattern = rf"(?i)\bhey\s+{escaped}(?!\w)[,\s.:!?-]*(.*)$"
    match = re.search(pattern, text)
    if not match:
        return (False, "")
    trailing = re.sub(r"\[unk\]", " ", match.group(1) or "")
    trailing = re.sub(r"\s+", " ", trailing).strip(" ,.!?-")
    return (True, trailing)


def _pcm16_level_pct(chunk: bytes) -> int:
    if len(chunk) < 2:
        return 0
    count = len(chunk) // 2
    samples = struct.unpack(f"<{count}h", chunk[: count * 2])
    if not samples:
        return 0
    rms = math.sqrt(sum(s * s for s in samples) / count) / 32768.0
    return min(100, int(rms * 420))


class LocalWakeWordService:
    """Manages an offline Vosk wake-word listener thread for 'Hey {room name}'."""

    def __init__(
        self,
        model_path: Path = DEFAULT_VOSK_MODEL_PATH,
        on_wake: Callable[[int, str], None] | None = None,
        on_command: Callable[[int, str, str], dict[str, Any] | None] | None = None,
    ) -> None:
        self._model_path = Path(model_path)
        self._on_wake = on_wake
        self._on_command = on_command
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._model: Any | None = None

        self._running = False
        self._wake_name: str = "sunflower"
        self._device_index: int | None = None
        self._device_name: str = ""
        self._mic_level: int = 0
        self._last_heard: str = ""
        self._last_phrase: str = ""
        self._last_wake_id: int = 0
        self._last_wake_at: float | None = None
        self._last_initial_command: str = ""
        self._last_command_id: int = 0
        self._last_command: str = ""
        self._last_reply: str = ""
        self._last_tool: str = ""
        self._last_wake_ms: int = 0
        self._ignore_until: float = 0.0
        self._error: str | None = None

    def set_on_wake(self, callback: Callable[[int, str], None]) -> None:
        self._on_wake = callback

    def set_on_command(
        self, callback: Callable[[int, str, str], dict[str, Any] | None]
    ) -> None:
        self._on_command = callback

    @property
    def model_ready(self) -> bool:
        return (self._model_path / "am" / "final.mdl").exists()

    def list_devices(self) -> list[dict[str, Any]]:
        try:
            import sounddevice as sd

            default_in = sd.default.device[0] if sd.default.device else None
            seen_names: set[str] = set()
            devices: list[dict[str, Any]] = []
            for idx, dev in enumerate(sd.query_devices()):
                if int(dev.get("max_input_channels", 0)) <= 0:
                    continue
                name = str(dev.get("name", "")).strip()
                if not name or name in seen_names:
                    continue
                seen_names.add(name)
                devices.append(
                    {
                        "index": idx,
                        "name": name,
                        "default_samplerate": int(dev.get("default_samplerate", 16000)),
                        "is_default": idx == default_in,
                    }
                )
            return devices
        except Exception:
            return []

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "model_ready": self.model_ready,
                "wake_name": self._wake_name,
                "wake_phrase": f"hey {self._wake_name}",
                "device_index": self._device_index,
                "device_name": self._device_name,
                "mic_level": self._mic_level,
                "last_heard": self._last_heard,
                "last_phrase": self._last_phrase,
                "last_wake_id": self._last_wake_id,
                "last_wake_at": self._last_wake_at,
                "last_initial_command": self._last_initial_command,
                "last_command_id": self._last_command_id,
                "last_command": self._last_command,
                "last_reply": self._last_reply,
                "last_tool": self._last_tool,
                "last_wake_ms": self._last_wake_ms,
                "error": self._error,
            }

    def start(self, device_index: int | None = None, wake_name: str = "sunflower") -> None:
        norm_name = normalize_wake_name(wake_name)
        if not self.model_ready:
            with self._lock:
                self._wake_name = norm_name
                self._error = f"Vosk model not found at {self._model_path}"
                self._running = False
            return

        self.stop()
        with self._lock:
            self._error = None
            self._last_heard = ""
            self._mic_level = 0
            self._wake_name = norm_name
            self._device_index = device_index
            self._stop_event = threading.Event()
            self._running = True
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(device_index, norm_name, self._stop_event),
                daemon=True,
                name="sunflower-wake-vosk",
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            self._running = False
            self._mic_level = 0
            self._thread = None

    def _get_model(self) -> Any:
        if self._model is None:
            import vosk

            vosk.SetLogLevel(-1)
            self._model = vosk.Model(str(self._model_path))
        return self._model

    def _run_loop(
        self, device_index: int | None, wake_name: str, stop_event: threading.Event
    ) -> None:
        audio_q: queue.Queue[bytes] = queue.Queue()
        try:
            import sounddevice as sd
            import vosk

            model = self._get_model()
            dev_info = sd.query_devices(device_index, "input")
            dev_name = str(dev_info.get("name", "Default"))
            native_sr = int(dev_info.get("default_samplerate", 16000))
            sample_rate = 16000
            try:
                sd.check_input_settings(device=device_index, channels=1, samplerate=sample_rate)
            except Exception:
                sample_rate = native_sr

            with self._lock:
                self._device_name = dev_name

            grammar = build_wake_grammar(wake_name)
            rec = vosk.KaldiRecognizer(model, float(sample_rate), json.dumps(grammar))
            rec.SetWords(False)

            def callback(indata, _frames, _time_info, _status):
                if not stop_event.is_set():
                    audio_q.put(bytes(indata))

            blocksize = max(512, sample_rate // 10)
            with sd.RawInputStream(
                samplerate=sample_rate,
                blocksize=blocksize,
                device=device_index,
                dtype="int16",
                channels=1,
                callback=callback,
            ):
                while not stop_event.is_set():
                    try:
                        data = audio_q.get(timeout=0.25)
                    except queue.Empty:
                        continue

                    lvl = _pcm16_level_pct(data)
                    with self._lock:
                        self._mic_level = lvl
                        ignoring = time.monotonic() < self._ignore_until
                    if ignoring:
                        rec.Reset()
                        continue

                    if rec.AcceptWaveform(data):
                        parsed = json.loads(rec.Result() or "{}")
                        text = str(parsed.get("text", "")).strip()
                    else:
                        parsed = json.loads(rec.PartialResult() or "{}")
                        text = str(parsed.get("partial", "")).strip()

                    matched, trailing = parse_wake_and_command(text, wake_name=wake_name)
                    if matched:
                        wake_started = time.perf_counter()
                        cmd_text = trailing
                        if not cmd_text and self._on_command is not None:
                            cmd_text = self._capture_local_command(
                                audio_q, model, sample_rate, stop_event
                            )

                        # Try zero-LLM instant local execution strictly after wake.
                        cmd_result: dict[str, Any] | None = None
                        if cmd_text and self._on_command is not None:
                            try:
                                cmd_result = self._on_command(
                                    self._last_command_id + 1, text, cmd_text
                                )
                            except Exception:
                                cmd_result = None

                        elapsed_ms = int((time.perf_counter() - wake_started) * 1000)
                        if cmd_result and cmd_result.get("matched"):
                            with self._lock:
                                self._last_heard = text
                                self._last_phrase = text
                                self._last_command_id += 1
                                self._last_command = cmd_text
                                self._last_reply = str(cmd_result.get("reply", "Done."))
                                self._last_tool = str(cmd_result.get("tool_name", ""))
                                self._last_wake_ms = elapsed_ms
                                # Suppress re-triggering on Sunflower's own chime/TTS.
                                self._ignore_until = time.monotonic() + 0.75
                            rec.Reset()
                            continue

                        if cmd_result and cmd_result.get("eager_executed"):
                            cmd_text = str(cmd_result.get("remainder") or cmd_text)

                        with self._lock:
                            self._last_heard = text
                            self._last_wake_id += 1
                            self._last_phrase = text
                            self._last_initial_command = cmd_text
                            self._last_wake_at = time.time()
                            self._last_wake_ms = elapsed_ms
                            self._running = False
                            self._mic_level = 0
                            wake_id = self._last_wake_id
                        stop_event.set()
                        cb = self._on_wake
                        if cb is not None:
                            try:
                                cb(wake_id, text)
                            except Exception:
                                pass
                        return
        except Exception as exc:
            with self._lock:
                self._error = f"{type(exc).__name__}: {exc}"
                self._running = False
                self._mic_level = 0
        finally:
            with self._lock:
                self._running = False
                self._mic_level = 0

    def _capture_local_command(
        self,
        audio_q: queue.Queue[bytes],
        model: Any,
        sample_rate: int,
        stop_event: threading.Event,
    ) -> str:
        """Listen briefly on-device right after 'hey {name}' for instant zero-LLM commands."""
        import vosk

        cmd_rec = vosk.KaldiRecognizer(model, float(sample_rate))
        cmd_rec.SetWords(False)
        started = time.monotonic()
        last_voice = started
        heard_speech = False
        best_text = ""

        while not stop_event.is_set():
            now = time.monotonic()
            elapsed = now - started
            # Bare "Hey {name}" hands off to LiveKit fast (~0.22s silence instead of 0.45s).
            if not heard_speech and elapsed >= 0.22:
                break
            if heard_speech and (now - last_voice) >= 0.30:
                break
            if elapsed >= 1.6:
                break
            try:
                data = audio_q.get(timeout=0.12)
            except queue.Empty:
                continue

            lvl = _pcm16_level_pct(data)
            with self._lock:
                self._mic_level = lvl
            if lvl >= 10:
                heard_speech = True
                last_voice = time.monotonic()

            if cmd_rec.AcceptWaveform(data):
                text = str(json.loads(cmd_rec.Result() or "{}").get("text", "")).strip()
                if text:
                    best_text = (best_text + " " + text).strip()
            else:
                partial = str(json.loads(cmd_rec.PartialResult() or "{}").get("partial", "")).strip()
                if partial:
                    heard_speech = True
                    last_voice = time.monotonic()
                    if not best_text:
                        best_text = partial
        final_text = str(json.loads(cmd_rec.FinalResult() or "{}").get("text", "")).strip()
        if final_text:
            best_text = final_text
        return re.sub(r"\s+", " ", best_text).strip()
