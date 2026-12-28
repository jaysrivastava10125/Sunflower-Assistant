"""Start Sunflower Control API (127.0.0.1:8000) and Windows Agent (127.0.0.1:8001) together."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware

from sunflower_control_api.app import create_app
from sunflower_control_api.config import Settings
from sunflower_protocol.safety import ApprovalService, KillSwitch, SafetyGate
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.server import (
    PendingApprovalQueue,
    create_agent_app,
    warmup_background,
)
from sunflower_windows_agent.tools import DEFAULT_ALLOWED_APPS, WindowsToolContext


def _parse_study_roots() -> list[Path]:
    raw = os.getenv("SUNFLOWER_STUDY_ROOTS", r"D:\study")
    roots = [Path(p.strip()) for p in raw.split(",") if p.strip()]
    return roots or [Path(r"D:\study")]


def build_agent_app():
    settings = Settings.from_env()
    secret = os.getenv("SUNFLOWER_APPROVAL_SECRET", settings.jwt_secret)
    ttl = int(os.getenv("SUNFLOWER_APPROVAL_TTL_SECONDS", "120"))
    approvals = ApprovalService(secret, ttl_seconds=ttl)
    kill_switch = KillSwitch()
    ctx = WindowsToolContext(
        allowed_roots=_parse_study_roots(),
        allowed_apps=dict(DEFAULT_ALLOWED_APPS),
    )
    dispatcher = WindowsDispatcher(SafetyGate(approvals, kill_switch), ctx)
    remote_enabled = os.getenv("SUNFLOWER_REMOTE_CONTROL", "false").strip().lower() == "true"
    app = create_agent_app(
        dispatcher=dispatcher,
        approvals=approvals,
        kill_switch=kill_switch,
        queue=PendingApprovalQueue(),
        remote_control_enabled=remote_enabled,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:8000", "http://localhost:8000"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


def main() -> None:
    load_dotenv()
    warmup_background()
    print("Sunflower Local Control Hub starting:")
    print("  Console UI    : http://127.0.0.1:8000/ui")
    print("  Control API   : http://127.0.0.1:8000/health")
    print("  Windows Agent : http://127.0.0.1:8001/agent/status")

    agent_thread = threading.Thread(
        target=lambda: uvicorn.run(
            build_agent_app(), host="127.0.0.1", port=8001, log_level="warning"
        ),
        daemon=True,
    )
    agent_thread.start()
    control_app = create_app()
    control_app.state.study_roots = _parse_study_roots()
    uvicorn.run(control_app, host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
