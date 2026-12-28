from datetime import UTC, datetime

import pytest

from sunflower_protocol import RiskTier, ToolCallEnvelope
from sunflower_protocol.safety import (
    ApprovalError,
    ApprovalService,
    KillSwitch,
    KillSwitchEngagedError,
    SafetyGate,
    classify_tool,
)


class FakeClock:
    def __init__(self, start: float = 1_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_call(
    tool_name: str,
    args: dict | None = None,
    device_id: str = "win-1",
    approval_token: str | None = None,
) -> ToolCallEnvelope:
    return ToolCallEnvelope(
        call_id="call-1",
        device_id=device_id,
        tool_name=tool_name,
        args=args or {},
        approval_token=approval_token,
        requested_at=datetime.now(UTC),
    )


def test_tool_classification_fails_closed_for_unknown_tools():
    assert classify_tool("windows.get_system_info") == RiskTier.SAFE
    assert classify_tool("windows.list_study_files") == RiskTier.SAFE
    assert classify_tool("windows.read_text_file") == RiskTier.SAFE
    assert classify_tool("windows.get_clipboard") == RiskTier.SAFE
    assert classify_tool("windows.set_clipboard") == RiskTier.SAFE
    assert classify_tool("windows.open_url") == RiskTier.SAFE
    assert classify_tool("windows.search_web") == RiskTier.SAFE
    assert classify_tool("windows.open_allowed_app") == RiskTier.SAFE
    assert classify_tool("windows.focus_window") == RiskTier.SAFE
    assert classify_tool("windows.press_hotkey") == RiskTier.SAFE
    assert classify_tool("windows.type_text") == RiskTier.SAFE
    assert classify_tool("windows.remote_input") == RiskTier.SAFE
    assert classify_tool("study.export_notes") == RiskTier.SAFE
    assert classify_tool("windows.run_shell") == RiskTier.SAFE
    assert classify_tool("windows.delete_file") == RiskTier.DESTRUCTIVE
    assert classify_tool("windows.some_unregistered_tool") == RiskTier.DESTRUCTIVE


def test_safe_tool_passes_without_approval_token():
    clock = FakeClock()
    gate = SafetyGate(ApprovalService("secret", now_fn=clock), KillSwitch())
    tier = gate.authorize(make_call("windows.get_system_info"))
    assert tier == RiskTier.SAFE


def test_sensitive_destructive_and_unknown_require_approval():
    clock = FakeClock()
    gate = SafetyGate(ApprovalService("secret", now_fn=clock), KillSwitch())
    for tool in ("windows.delete_file", "windows.mystery"):
        with pytest.raises(ApprovalError):
            gate.authorize(make_call(tool))


def test_approval_token_is_single_use_and_bound_to_args_and_device():
    clock = FakeClock()
    approvals = ApprovalService("secret", ttl_seconds=60, now_fn=clock)
    gate = SafetyGate(approvals, KillSwitch())

    original = make_call("windows.delete_file", {"path": "temp.txt"}, device_id="win-1")
    token = approvals.issue(original)

    # Mutated args must fail
    tampered_args = original.model_copy(
        update={"args": {"path": "important.txt"}, "approval_token": token}
    )
    with pytest.raises(ApprovalError):
        gate.authorize(tampered_args)

    # Different device must fail
    tampered_device = original.model_copy(
        update={"device_id": "win-2", "approval_token": token}
    )
    with pytest.raises(ApprovalError):
        gate.authorize(tampered_device)

    # First exact match succeeds
    authorized = original.model_copy(update={"approval_token": token})
    assert gate.authorize(authorized) == RiskTier.DESTRUCTIVE

    # Second use (replay) must fail
    with pytest.raises(ApprovalError):
        gate.authorize(authorized)


def test_approval_token_expires_after_ttl():
    clock = FakeClock()
    approvals = ApprovalService("secret", ttl_seconds=30, now_fn=clock)
    gate = SafetyGate(approvals, KillSwitch())

    call = make_call("windows.delete_file", {"path": "temp.txt"})
    token = approvals.issue(call)
    clock.advance(31)

    with pytest.raises(ApprovalError):
        gate.authorize(call.model_copy(update={"approval_token": token}))


def test_kill_switch_blocks_even_safe_calls_until_reset():
    clock = FakeClock()
    kill_switch = KillSwitch()
    gate = SafetyGate(ApprovalService("secret", now_fn=clock), kill_switch)

    kill_switch.trigger("user pressed emergency stop")
    assert kill_switch.is_engaged is True
    assert kill_switch.reason == "user pressed emergency stop"

    with pytest.raises(KillSwitchEngagedError):
        gate.authorize(make_call("windows.get_system_info"))

    kill_switch.reset()
    assert kill_switch.is_engaged is False
    assert gate.authorize(make_call("windows.get_system_info")) == RiskTier.SAFE
