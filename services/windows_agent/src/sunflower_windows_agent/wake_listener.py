"""Offline local Windows 'Hey Sunflower' wake-word listener (Vosk + sounddevice).

Runs natively on the Windows microphone so wake-word detection works in ANY browser
(Brave, Chrome, Edge, Firefox) and even when the browser window is minimized —
zero cloud audio cost while waiting in standby.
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

WAKE_GRAMMAR = [
    "hey sunflower",
    "hi sunflower",
    "ok sunflower",
    "okay sunflower",
    "hey sun flower",
    "sunflower",
    "[unk]",
]

_LOCAL_WAKE_RE = re.compile(
    r"(?i)\b(?:(?:hey|hi|ok|okay)\s+)?sun\s*flower\b"
)


def matches_local_wake(text: str) -> bool:
    """Return True when Vosk recognized 'Hey Sunflower' (never matches '[unk]')."""
    if not text:
        return False
    return bool(_LOCAL_WAKE_RE.search(text))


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
    """Manages an offline Vosk wake-word listener thread with automatic mic release on wake."""

    def __init__(
        self,
        model_path: Path = DEFAULT_VOSK_MODEL_PATH,
        on_wake: Callable[[int, str], None] | None = None,
    ) -> None:
        self._model_path = Path(model_path)
        self._on_wake = on_wake
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._model: Any | None = None

        self._running = False
        self._device_index: int | None = None
        self._device_name: str = ""
        self._mic_level: int = 0
        self._last_heard: str = ""
        self._last_phrase: str = ""
        self._last_wake_id: int = 0
        self._last_wake_at: float | None = None
        self._error: str | None = None

    def set_on_wake(self, callback: Callable[[int, str], None]) -> None:
        self._on_wake = callback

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
                "device_index": self._device_index,
                "device_name": self._device_name,
                "mic_level": self._mic_level,
                "last_heard": self._last_heard,
                "last_phrase": self._last_phrase,
                "last_wake_id": self._last_wake_id,
                "last_wake_at": self._last_wake_at,
                "error": self._error,
            }

    def start(self, device_index: int | None = None) -> None:
        if not self.model_ready:
            with self._lock:
                self._error = f"Vosk model not found at {self._model_path}"
                self._running = False
            return

        self.stop()
        with self._lock:
            self._error = None
            self._last_heard = ""
            self._mic_level = 0
            self._device_index = device_index
            self._stop_event = threading.Event()
            self._running = True
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(device_index, self._stop_event),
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

    def _run_loop(self, device_index: int | None, stop_event: threading.Event) -> None:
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

            rec = vosk.KaldiRecognizer(model, float(sample_rate), json.dumps(WAKE_GRAMMAR))
            rec.SetWords(False)

            def callback(indata, _frames, _time_info, _status):
                if not stop_event.is_set():
                    audio_q.put(bytes(indata))

            blocksize = max(1024, sample_rate // 4)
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

                    if rec.AcceptWaveform(data):
                        parsed = json.loads(rec.Result() or "{}")
                        text = str(parsed.get("text", "")).strip()
                    else:
                        parsed = json.loads(rec.PartialResult() or "{}")
                        text = str(parsed.get("partial", "")).strip()

                    if text and text != "[unk]":
                        with self._lock:
                            self._last_heard = text
                    if matches_local_wake(text):
                        with self._lock:
                            self._last_wake_id += 1
                            self._last_phrase = text
                            self._last_wake_at = time.time()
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
