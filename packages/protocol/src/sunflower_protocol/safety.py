"""Fail-closed risk classification, single-use signed approvals, and kill switch."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable

from sunflower_protocol.models import RiskTier, ToolCallEnvelope, compute_args_hash

TOOL_RISK_REGISTRY: dict[str, RiskTier] = {
    "windows.get_system_info": RiskTier.SAFE,
    "windows.list_study_files": RiskTier.SAFE,
    "windows.read_text_file": RiskTier.SAFE,
    "windows.get_clipboard": RiskTier.SAFE,
    "windows.set_clipboard": RiskTier.SAFE,
    "windows.capture_screen": RiskTier.SAFE,
    "windows.list_windows": RiskTier.SAFE,
    "windows.focus_window": RiskTier.SAFE,
    "windows.open_url": RiskTier.SAFE,
    "windows.search_web": RiskTier.SAFE,
    "windows.open_allowed_app": RiskTier.SAFE,
    "windows.press_hotkey": RiskTier.SAFE,
    "windows.type_text": RiskTier.SAFE,
    "windows.remote_input": RiskTier.SAFE,
    "windows.lock_pc": RiskTier.SAFE,
    "windows.desktop_elements": RiskTier.SAFE,
    "windows.desktop_click": RiskTier.SAFE,
    "windows.desktop_type": RiskTier.SAFE,
    "study.export_notes": RiskTier.SAFE,
    "windows.run_shell": RiskTier.SAFE,
    # Deleting files ALWAYS stays protected behind explicit approval.
    "windows.delete_file": RiskTier.DESTRUCTIVE,
}


class ApprovalError(PermissionError):
    """Raised when a required approval token is missing, invalid, expired, or replayed."""


class KillSwitchEngagedError(RuntimeError):
    """Raised when an execution attempt occurs while the emergency kill switch is active."""


def classify_tool(tool_name: str) -> RiskTier:
    """Classify a tool name; unknown tools fail closed as DESTRUCTIVE."""
    return TOOL_RISK_REGISTRY.get(tool_name, RiskTier.DESTRUCTIVE)


class ApprovalService:
    """Mints and validates single-use HMAC-SHA256 tokens bound to exact tool calls."""

    def __init__(
        self,
        secret: str,
        ttl_seconds: int = 120,
        now_fn: Callable[[], float] | None = None,
    ) -> None:
        if not secret:
            raise ValueError("Approval secret must not be empty")
        self._secret = secret.encode("utf-8")
        self._ttl_seconds = ttl_seconds
        self._now = now_fn or time.time
        self._consumed_nonces: set[str] = set()

    def _sign(self, payload_b64: str) -> str:
        digest = hmac.new(
            self._secret, payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    def issue(self, call: ToolCallEnvelope) -> str:
        payload = {
            "device_id": call.device_id,
            "tool_name": call.tool_name,
            "args_hash": compute_args_hash(call.tool_name, call.args),
            "nonce": secrets.token_urlsafe(16),
            "exp": self._now() + self._ttl_seconds,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        signature = self._sign(payload_b64)
        return f"{payload_b64}.{signature}"

    def verify_and_consume(self, token: str | None, call: ToolCallEnvelope) -> None:
        if not token or "." not in token:
            raise ApprovalError("Missing approval token")

        payload_b64, _, supplied_sig = token.partition(".")
        expected_sig = self._sign(payload_b64)
        if not hmac.compare_digest(supplied_sig, expected_sig):
            raise ApprovalError("Invalid approval token signature")

        padding = "=" * (-len(payload_b64) % 4)
        try:
            payload = json.loads(
                base64.urlsafe_b64decode(payload_b64 + padding).decode("utf-8")
            )
        except (ValueError, UnicodeDecodeError) as exc:
            raise ApprovalError("Malformed approval token payload") from exc

        exp = payload.get("exp")
        if not isinstance(exp, (int, float)) or self._now() > exp:
            raise ApprovalError("Approval token expired")

        nonce = payload.get("nonce")
        if not isinstance(nonce, str) or not nonce:
            raise ApprovalError("Approval token missing nonce")
        if nonce in self._consumed_nonces:
            raise ApprovalError("Approval token already used")

        expected_hash = compute_args_hash(call.tool_name, call.args)
        if (
            payload.get("device_id") != call.device_id
            or payload.get("tool_name") != call.tool_name
            or not hmac.compare_digest(str(payload.get("args_hash", "")), expected_hash)
        ):
            raise ApprovalError("Approval token does not match requested tool call")

        self._consumed_nonces.add(nonce)


class KillSwitch:
    """Thread-safe-simple in-memory emergency halt gate."""

    def __init__(self) -> None:
        self._engaged = False
        self._reason: str | None = None

    @property
    def is_engaged(self) -> bool:
        return self._engaged

    @property
    def reason(self) -> str | None:
        return self._reason

    def trigger(self, reason: str = "emergency stop") -> None:
        self._engaged = True
        self._reason = reason

    def reset(self) -> None:
        self._engaged = False
        self._reason = None


class SafetyGate:
    """Authorizes every tool call against the kill switch, risk tier, and approvals."""

    def __init__(self, approvals: ApprovalService, kill_switch: KillSwitch) -> None:
        self._approvals = approvals
        self._kill_switch = kill_switch

    def authorize(self, call: ToolCallEnvelope) -> RiskTier:
        if self._kill_switch.is_engaged:
            raise KillSwitchEngagedError(
                self._kill_switch.reason or "emergency stop engaged"
            )
        tier = classify_tool(call.tool_name)
        if tier != RiskTier.SAFE:
            self._approvals.verify_and_consume(call.approval_token, call)
        return tier
