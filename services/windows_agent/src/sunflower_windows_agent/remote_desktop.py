"""Windows screen capture, coordinate scaling, and safe input injection."""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict


@dataclass(frozen=True)
class MonitorRect:
    index: int
    left: int
    top: int
    width: int
    height: int


class CoordinateMapper:
    """Maps normalized [0..1] pointer coordinates to exact monitor pixel coordinates."""

    def __init__(self, monitor: MonitorRect) -> None:
        if monitor.width <= 0 or monitor.height <= 0:
            raise ValueError("Monitor dimensions must be positive")
        self._monitor = monitor

    def to_pixels(self, norm_x: float, norm_y: float) -> tuple[int, int]:
        cx = max(0.0, min(1.0, float(norm_x)))
        cy = max(0.0, min(1.0, float(norm_y)))
        px = self._monitor.left + round(cx * (self._monitor.width - 1))
        py = self._monitor.top + round(cy * (self._monitor.height - 1))
        return px, py


class RemoteInputEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["move", "click", "double_click", "right_click", "scroll", "text"]
    x: float | None = None
    y: float | None = None
    button: Literal["left", "right", "middle"] = "left"
    delta_y: int = 0
    text: str = ""
    monitor_index: int = 1


class InputBackend(Protocol):
    def move_mouse(self, x: int, y: int) -> None: ...
    def mouse_click(self, button: str, double: bool = False) -> None: ...
    def mouse_scroll(self, delta_y: int) -> None: ...
    def type_text(self, text: str) -> None: ...


class Win32InputBackend:
    """Lightweight Windows mouse & Unicode keyboard backend via ctypes user32."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32  # type: ignore[attr-defined]

    def move_mouse(self, x: int, y: int) -> None:
        self._user32.SetCursorPos(int(x), int(y))

    def mouse_click(self, button: str, double: bool = False) -> None:
        flags = {
            "left": (0x0002, 0x0004),
            "right": (0x0008, 0x0010),
            "middle": (0x0020, 0x0040),
        }.get(button, (0x0002, 0x0004))
        count = 2 if double else 1
        for _ in range(count):
            self._user32.mouse_event(flags[0], 0, 0, 0, 0)
            self._user32.mouse_event(flags[1], 0, 0, 0, 0)

    def mouse_scroll(self, delta_y: int) -> None:
        self._user32.mouse_event(0x0800, 0, 0, int(delta_y), 0)

    def type_text(self, text: str) -> None:
        if not text:
            return
        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002
        INPUT_KEYBOARD = 1

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class _INPUTUNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("union", _INPUTUNION)]

        for ch in text:
            code = ord(ch)
            down = INPUT(
                type=INPUT_KEYBOARD,
                union=_INPUTUNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0)),
            )
            up = INPUT(
                type=INPUT_KEYBOARD,
                union=_INPUTUNION(
                    ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
                ),
            )
            arr = (INPUT * 2)(down, up)
            self._user32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(INPUT))


class InputInjector:
    def __init__(self, backend: InputBackend | None = None) -> None:
        self._backend = backend

    def _get_backend(self) -> InputBackend:
        if self._backend is None:
            self._backend = Win32InputBackend()
        return self._backend

    def apply(self, event: RemoteInputEvent, monitor: MonitorRect) -> None:
        backend = self._get_backend()
        mapper = CoordinateMapper(monitor)

        if event.kind == "move":
            if event.x is None or event.y is None:
                raise ValueError("move requires x and y")
            backend.move_mouse(*mapper.to_pixels(event.x, event.y))
        elif event.kind in ("click", "double_click", "right_click"):
            if event.x is not None and event.y is not None:
                backend.move_mouse(*mapper.to_pixels(event.x, event.y))
            btn = "right" if event.kind == "right_click" else event.button
            backend.mouse_click(btn, double=(event.kind == "double_click"))
        elif event.kind == "scroll":
            backend.mouse_scroll(event.delta_y)
        elif event.kind == "text":
            backend.type_text(event.text[:512])


class ScreenCapturer:
    """Captures Windows monitor frames and encodes resized JPEG bytes."""

    def __init__(self, mss_factory: Callable[[], Any] | None = None) -> None:
        self._mss_factory = mss_factory

    def _open_mss(self) -> Any:
        if self._mss_factory is not None:
            return self._mss_factory()
        import mss

        return mss.mss()

    def list_monitors(self) -> list[MonitorRect]:
        sct = self._open_mss()
        try:
            rects: list[MonitorRect] = []
            # mss.monitors[0] is the virtual bounding box of all displays.
            for idx, m in enumerate(sct.monitors[1:], start=1):
                rects.append(
                    MonitorRect(
                        index=idx,
                        left=int(m["left"]),
                        top=int(m["top"]),
                        width=int(m["width"]),
                        height=int(m["height"]),
                    )
                )
            return rects
        finally:
            sct.close()

    def capture_jpeg(
        self, monitor_index: int = 1, max_width: int = 960, quality: int = 60
    ) -> bytes:
        from PIL import Image

        sct = self._open_mss()
        try:
            if monitor_index < 1 or monitor_index >= len(sct.monitors):
                monitor_index = 1
            raw = sct.grab(sct.monitors[monitor_index])
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        finally:
            sct.close()

        clamped_w = max(160, min(1920, int(max_width)))
        if img.width > clamped_w:
            ratio = clamped_w / float(img.width)
            img = img.resize(
                (clamped_w, max(1, round(img.height * ratio))),
                Image.Resampling.BILINEAR,
            )

        buf = BytesIO()
        img.save(buf, format="JPEG", quality=max(20, min(95, int(quality))), optimize=False)
        return buf.getvalue()


DEFAULT_VISION_MODEL = "gemini-3.5-flash-lite"
_VISION_CLIENT_CACHE: dict[str, Any] = {}
_MODEL_COOLDOWN: dict[str, float] = {}
_COOLDOWN_SECONDS = 120.0


def _check_model_cooldown(model_name: str) -> None:
    import time

    until = _MODEL_COOLDOWN.get(model_name, 0.0)
    if time.monotonic() < until:
        raise RuntimeError(
            f"Vision model '{model_name}' in cooldown after recent failure; retry shortly."
        )


def _mark_model_failed(model_name: str) -> None:
    import time

    _MODEL_COOLDOWN[model_name] = time.monotonic() + _COOLDOWN_SECONDS


def _mark_model_ok(model_name: str) -> None:
    _MODEL_COOLDOWN.pop(model_name, None)


def _get_vision_client(api_key: str) -> Any:
    """Reuse a single genai.Client per API key to avoid cold TLS handshakes per call."""
    client = _VISION_CLIENT_CACHE.get(api_key)
    if client is None:
        from google import genai

        client = genai.Client(api_key=api_key)
        _VISION_CLIENT_CACHE[api_key] = client
    return client


def analyze_screen_with_gemini(
    jpeg_bytes: bytes,
    question: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Read a screenshot with Gemini Vision using a pooled client for minimum latency."""
    import os

    from google.genai import types

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    chosen_model = (model or os.getenv("GEMINI_VISION_MODEL", DEFAULT_VISION_MODEL)).strip() or DEFAULT_VISION_MODEL
    _check_model_cooldown(chosen_model)
    prompt = (
        "Read this Windows screenshot carefully and answer concisely for a voice assistant.\n"
        "Include: exact visible text/errors/active tab/app, and if the user wants to click or interact "
        "with a button, link, or input box, give its normalized center coordinates (x, y) in range 0.00 to 1.00 "
        "where (0.00, 0.00) is top-left and (1.00, 1.00) is bottom-right.\n\n"
        f"Question: {question.strip() or 'Describe what is on screen right now.'}"
    )
    client = _get_vision_client(api_key)
    try:
        response = client.models.generate_content(
            model=chosen_model,
            contents=[
                types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                prompt,
            ],
        )
    except Exception:
        _mark_model_failed(chosen_model)
        raise
    _mark_model_ok(chosen_model)
    return {
        "model": chosen_model,
        "analysis": (response.text or "").strip(),
    }


def pick_tag_with_gemini(
    jpeg_bytes: bytes,
    target: str,
    model: str | None = None,
) -> str:
    """Ask fast Gemini Vision to return ONLY the numbered red Set-of-Marks tag for target."""
    import os

    from google.genai import types

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    chosen_model = (
        model or os.getenv("GEMINI_VISION_MODEL", DEFAULT_VISION_MODEL)
    ).strip() or DEFAULT_VISION_MODEL
    _check_model_cooldown(chosen_model)
    prompt = (
        "Small numbered red tags mark clickable items in this screenshot. "
        f'Which tag number is on: "{target.strip()[:160]}"? '
        "Reply with ONLY the integer number, or NONE."
    )
    client = _get_vision_client(api_key)
    try:
        response = client.models.generate_content(
            model=chosen_model,
            contents=[
                types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                prompt,
            ],
        )
    except Exception:
        _mark_model_failed(chosen_model)
        raise
    _mark_model_ok(chosen_model)
    return (response.text or "").strip()
