"""LiveKit room JWT minting without requiring live network calls."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt


class LiveKitNotConfiguredError(RuntimeError):
    """Raised when LiveKit URL/API key/secret are not set."""


def mint_livekit_token(
    *,
    api_key: str,
    api_secret: str,
    identity: str,
    room: str,
    name: str,
    ttl_seconds: int = 3600,
    agent_name: str | None = None,
) -> str:
    if not api_key or not api_secret:
        raise LiveKitNotConfiguredError("LiveKit API credentials are not configured")

    now = datetime.now(UTC)
    payload: dict = {
        "iss": api_key,
        "sub": identity,
        "name": name,
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        "video": {
            "roomJoin": True,
            "room": room,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
        },
    }
    if agent_name:
        payload["roomConfig"] = {"agents": [{"agentName": agent_name}]}
    return jwt.encode(payload, api_secret, algorithm="HS256")
