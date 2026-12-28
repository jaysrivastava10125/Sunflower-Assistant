"""Core typed schemas and platform capability definitions for Sunflower."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator


class DevicePlatform(StrEnum):
    WINDOWS = "windows"
    ANDROID = "android"
    IOS = "ios"


class ScreenControlMode(StrEnum):
    FULL_CONTROL = "full_control"
    VIEW_ONLY = "view_only"
    NONE = "none"


class RiskTier(StrEnum):
    SAFE = "safe"
    SENSITIVE = "sensitive"
    DESTRUCTIVE = "destructive"


class StudyPersona(StrEnum):
    CLASSIC = "classic"
    MENTOR = "mentor"
    DRILL = "drill"


class StudyBeat(StrEnum):
    KICKOFF = "kickoff"
    EXPLAIN = "explain"
    ASK = "ask"
    CHECK = "check"
    PRACTICE = "practice"
    WRAP_UP = "wrap_up"


class DeviceCapabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screen_share: bool
    remote_input: bool
    shell_exec: bool
    app_intents: bool
    notifications: bool
    voice_wake_word: bool
    screen_mode: ScreenControlMode


def default_capabilities_for(platform: DevicePlatform) -> DeviceCapabilities:
    """Return the verified OS-allowed capability ceiling for a platform."""
    if platform == DevicePlatform.IOS:
        # Stock iOS sandboxes block remote OS-wide touch/keyboard injection.
        return DeviceCapabilities(
            screen_share=True,
            remote_input=False,
            shell_exec=False,
            app_intents=True,
            notifications=True,
            voice_wake_word=False,
            screen_mode=ScreenControlMode.VIEW_ONLY,
        )
    if platform == DevicePlatform.ANDROID:
        return DeviceCapabilities(
            screen_share=True,
            remote_input=True,
            shell_exec=False,
            app_intents=True,
            notifications=True,
            voice_wake_word=True,
            screen_mode=ScreenControlMode.FULL_CONTROL,
        )
    return DeviceCapabilities(
        screen_share=True,
        remote_input=True,
        shell_exec=True,
        app_intents=True,
        notifications=True,
        voice_wake_word=True,
        screen_mode=ScreenControlMode.FULL_CONTROL,
    )


def enforce_platform_capabilities(
    platform: DevicePlatform, requested: DeviceCapabilities | None
) -> DeviceCapabilities:
    """Clamp requested capabilities so clients cannot claim disallowed OS rights."""
    ceiling = default_capabilities_for(platform)
    if requested is None:
        return ceiling

    if platform == DevicePlatform.IOS:
        allowed_mode = (
            requested.screen_mode
            if requested.screen_mode in (ScreenControlMode.VIEW_ONLY, ScreenControlMode.NONE)
            else ScreenControlMode.VIEW_ONLY
        )
    else:
        allowed_mode = requested.screen_mode

    return DeviceCapabilities(
        screen_share=requested.screen_share and ceiling.screen_share,
        remote_input=requested.remote_input and ceiling.remote_input,
        shell_exec=requested.shell_exec and ceiling.shell_exec,
        app_intents=requested.app_intents and ceiling.app_intents,
        notifications=requested.notifications and ceiling.notifications,
        voice_wake_word=requested.voice_wake_word and ceiling.voice_wake_word,
        screen_mode=allowed_mode,
    )


def compute_args_hash(tool_name: str, args: dict[str, Any]) -> str:
    """Return canonical SHA-256 hex digest binding tool name and exact arguments."""
    canonical = json.dumps(
        {"tool_name": tool_name, "args": args},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ToolCallEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: str
    device_id: str
    tool_name: str
    args: dict[str, Any] = {}
    approval_token: str | None = None
    requested_at: datetime

    @field_validator("call_id", "device_id", "tool_name")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank")
        return stripped


class ToolResultEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: str
    ok: bool
    risk_tier: RiskTier
    output: dict[str, Any] | None = None
    error: str | None = None
    executed_at: datetime


class StudyCardPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_type: Literal["concept", "quiz", "flashcard", "timer", "status"]
    title: str
    body: str
    metadata: dict[str, Any] = {}
