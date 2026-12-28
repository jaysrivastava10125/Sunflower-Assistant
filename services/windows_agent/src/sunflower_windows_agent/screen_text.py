"""Offline Windows OCR + compact Set-of-Marks tag renderer for fast accurate clicking."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

_OCR_SCRIPT = Path(__file__).with_name("ocr.ps1")
_MAX_OCR_SIDE = 10000
_KIND_RE = re.compile(
    r"^(?:the|a|an)\s+|\s+(?:button|link|tab|menu|menu item|text|label|option|word|icon)$",
    re.I,
)
_SECRET_RE = re.compile(
    r"\b(?:password|passcode|pass code|pin|cvv|cvc)\b|पासवर्ड",
    re.I,
)


def ocr_image(img: Any, scale: int = 2) -> list[list[list[Any]]] | None:
    """Run Windows built-in offline OCR on a PIL Image; returns lines of [word, x, y, w, h]."""
    if not _OCR_SCRIPT.exists():
        return None
    clamped_scale = max(1, min(scale, _MAX_OCR_SIDE // max(1, img.width, img.height)))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "screen.png")
        resized = (
            img.resize((img.width * clamped_scale, img.height * clamped_scale))
            if clamped_scale > 1
            else img
        )
        resized.save(path)
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(_OCR_SCRIPT),
                    path,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
    if proc.returncode != 0:
        return None
    lines: list[list[list[Any]]] = []
    for raw in (proc.stdout or "").splitlines():
        if not raw.startswith("["):
            continue
        words = json.loads(raw)
        if words and isinstance(words[0], str):
            words = [words]
        lines.append(
            [
                [
                    str(w[0]),
                    float(w[1]) / clamped_scale,
                    float(w[2]) / clamped_scale,
                    float(w[3]) / clamped_scale,
                    float(w[4]) / clamped_scale,
                ]
                for w in words
            ]
        )
    return lines


def _norm_words(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text).strip().casefold()


def find_text_matches(
    lines: list[list[list[Any]]], target: str
) -> list[tuple[int, int, str]]:
    """Find center (x, y, line_text) for every line span matching target words."""
    want = (target or "").strip().strip("\"'“”")
    while (cut := _KIND_RE.sub("", want)) != want:
        want = cut
    want = _norm_words(want)
    if not want:
        return []
    hits: list[tuple[int, int, str]] = []
    for words in lines:
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                if _norm_words(" ".join(str(w[0]) for w in words[i:j])) != want:
                    continue
                left = float(words[i][1])
                right = float(words[j - 1][1]) + float(words[j - 1][3])
                top = min(float(w[2]) for w in words[i:j])
                bottom = max(float(w[2]) + float(w[4]) for w in words[i:j])
                line_text = " ".join(str(w[0]) for w in words)
                hits.append((round((left + right) / 2), round((top + bottom) / 2), line_text))
    return hits


def asks_for_secret(lines: list[list[list[Any]]]) -> bool:
    """Return True if recognized text contains password/PIN/card labels."""
    return any(_SECRET_RE.search(" ".join(str(w[0]) for w in words)) for words in lines)


def draw_set_of_marks(
    img: Any,
    marks: list[Any],
    box: tuple[int, int, int, int],
    *,
    max_width: int = 1280,
    quality: int = 75,
) -> bytes:
    """Draw small numbered red tags on clickable element corners and return JPEG bytes."""
    from PIL import ImageDraw, ImageFont

    canvas = img.copy().convert("RGB")
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.load_default(size=15)
    except TypeError:
        font = ImageFont.load_default()

    for idx, el in enumerate(marks, start=1):
        w = int(getattr(el, "width", 0))
        h = int(getattr(el, "height", 0))
        ex = int(getattr(el, "x", 0)) - w // 2 - int(box[0])
        ey = int(getattr(el, "y", 0)) - h // 2 - int(box[1])
        label = str(idx)
        tw = draw.textlength(label, font=font) if hasattr(draw, "textlength") else len(label) * 8
        draw.rectangle((ex, ey, ex + tw + 4, ey + 16), fill=(220, 0, 0))
        draw.text((ex + 2, ey), label, fill="white", font=font)

    if canvas.width > max_width:
        ratio = max_width / float(canvas.width)
        canvas = canvas.resize((max_width, max(1, round(canvas.height * ratio))))

    buf = BytesIO()
    canvas.save(buf, format="JPEG", quality=max(30, min(90, quality)))
    return buf.getvalue()
