"""Vercel serverless FastAPI entrypoint for Sunflower Control API & Neural HUD.

Serves the cloud control plane (pairing, JWT auth, LiveKit token minting, Study/Notes API,
and animated Neural HUD at /ui). Windows PC hardware control (Vosk mic, UIA, OCR, SendInput)
and the persistent LiveKit voice worker continue running locally on Windows.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel in (
    "packages/protocol/src",
    "services/control_api/src",
    "services/voice_brain/src",
):
    path_str = str(ROOT / rel)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

from sunflower_control_api.app import create_app  # noqa: E402

app = create_app()
