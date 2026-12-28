"""Safety-gated MCP-style dispatcher for Windows tool execution."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sunflower_protocol import RiskTier, ToolCallEnvelope, ToolResultEnvelope
from sunflower_protocol.safety import (
    ApprovalError,
    KillSwitchEngagedError,
    SafetyGate,
    classify_tool,
)
from sunflower_windows_agent.sandbox import PathAccessDenied
from sunflower_windows_agent.tools import WindowsToolContext, execute_windows_tool


class WindowsDispatcher:
    def __init__(
        self,
        safety_gate: SafetyGate,
        ctx: WindowsToolContext,
        audit_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._safety_gate = safety_gate
        self._ctx = ctx
        self._audit = audit_callback

    def _emit_audit(self, call: ToolCallEnvelope, result: ToolResultEnvelope) -> None:
        if self._audit is not None:
            self._audit(
                {
                    "call_id": call.call_id,
                    "device_id": call.device_id,
                    "tool_name": call.tool_name,
                    "risk_tier": result.risk_tier.value,
                    "ok": result.ok,
                    "error": result.error,
                    "executed_at": result.executed_at.isoformat(),
                }
            )

    def dispatch(self, call: ToolCallEnvelope) -> ToolResultEnvelope:
        tier = classify_tool(call.tool_name)
        now = datetime.now(UTC)
        try:
            tier = self._safety_gate.authorize(call)
            output = execute_windows_tool(call.tool_name, call.args, self._ctx)
            result = ToolResultEnvelope(
                call_id=call.call_id,
                ok=True,
                risk_tier=tier,
                output=output,
                error=None,
                executed_at=now,
            )
        except KillSwitchEngagedError:
            result = ToolResultEnvelope(
                call_id=call.call_id,
                ok=False,
                risk_tier=tier,
                error="kill_switch_engaged",
                executed_at=now,
            )
        except ApprovalError as exc:
            result = ToolResultEnvelope(
                call_id=call.call_id,
                ok=False,
                risk_tier=tier,
                error=str(exc),
                executed_at=now,
            )
        except PathAccessDenied as exc:
            result = ToolResultEnvelope(
                call_id=call.call_id,
                ok=False,
                risk_tier=tier,
                error=str(exc),
                executed_at=now,
            )
        except (PermissionError, FileNotFoundError, ValueError) as exc:
            result = ToolResultEnvelope(
                call_id=call.call_id,
                ok=False,
                risk_tier=tier,
                error=str(exc),
                executed_at=now,
            )
        except Exception:
            # Never leak internal tracebacks across remote RPC boundaries.
            result = ToolResultEnvelope(
                call_id=call.call_id,
                ok=False,
                risk_tier=tier if isinstance(tier, RiskTier) else RiskTier.DESTRUCTIVE,
                error="internal_execution_error",
                executed_at=now,
            )

        self._emit_audit(call, result)
        return result
