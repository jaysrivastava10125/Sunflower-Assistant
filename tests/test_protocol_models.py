from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from sunflower_protocol import (
    DevicePlatform,
    RiskTier,
    ScreenControlMode,
    StudyBeat,
    StudyCardPayload,
    StudyPersona,
    ToolCallEnvelope,
    ToolResultEnvelope,
    compute_args_hash,
    default_capabilities_for,
)


def test_ios_capabilities_reflect_view_only_sandbox():
    caps = default_capabilities_for(DevicePlatform.IOS)
    assert caps.screen_share is True
    assert caps.remote_input is False
    assert caps.shell_exec is False
    assert caps.app_intents is True
    assert caps.screen_mode == ScreenControlMode.VIEW_ONLY


def test_android_capabilities_support_full_control():
    caps = default_capabilities_for(DevicePlatform.ANDROID)
    assert caps.screen_share is True
    assert caps.remote_input is True
    assert caps.shell_exec is False
    assert caps.screen_mode == ScreenControlMode.FULL_CONTROL


def test_windows_capabilities_support_full_control_and_shell():
    caps = default_capabilities_for(DevicePlatform.WINDOWS)
    assert caps.screen_share is True
    assert caps.remote_input is True
    assert caps.shell_exec is True
    assert caps.screen_mode == ScreenControlMode.FULL_CONTROL


def test_compute_args_hash_is_canonical_across_key_order():
    h1 = compute_args_hash("windows.read_text_file", {"path": "a.md", "max_bytes": 100})
    h2 = compute_args_hash("windows.read_text_file", {"max_bytes": 100, "path": "a.md"})
    assert h1 == h2


def test_compute_args_hash_changes_when_tool_or_args_change():
    h_base = compute_args_hash("windows.read_text_file", {"path": "a.md"})
    h_diff_tool = compute_args_hash("windows.delete_file", {"path": "a.md"})
    h_diff_args = compute_args_hash("windows.read_text_file", {"path": "b.md"})
    assert h_base != h_diff_tool
    assert h_base != h_diff_args


def test_tool_call_envelope_rejects_blank_tool_name_and_extra_keys():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        ToolCallEnvelope(
            call_id="c1",
            device_id="dev-1",
            tool_name="   ",
            args={},
            requested_at=now,
        )
    with pytest.raises(ValidationError):
        ToolCallEnvelope(
            call_id="c1",
            device_id="dev-1",
            tool_name="windows.get_system_info",
            args={},
            requested_at=now,
            unexpected="boom",
        )


def test_study_enums_and_card_payload():
    assert {p.value for p in StudyPersona} == {"classic", "mentor", "drill"}
    assert {b.value for b in StudyBeat} == {
        "kickoff",
        "explain",
        "ask",
        "check",
        "practice",
        "wrap_up",
    }
    card = StudyCardPayload(
        card_type="quiz",
        title="Recursion Base Case",
        body="What happens if a recursive function has no base case?",
        metadata={"concept_id": "rec-1"},
    )
    assert card.card_type == "quiz"

    result = ToolResultEnvelope(
        call_id="c1",
        ok=True,
        risk_tier=RiskTier.SAFE,
        output={"status": "ok"},
        executed_at=datetime.now(UTC),
    )
    assert result.ok is True
