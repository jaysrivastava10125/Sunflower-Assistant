"""FastAPI local RPC server wrapping WindowsDispatcher with an approval queue."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from sunflower_protocol import RiskTier, ToolCallEnvelope
from sunflower_protocol.safety import ApprovalService, KillSwitch, classify_tool
from sunflower_windows_agent.dispatcher import WindowsDispatcher


@dataclass
class PendingApproval:
    request_id: str
    call: ToolCallEnvelope
    risk_tier: RiskTier
    created_at: datetime


class PendingApprovalQueue:
    """In-memory queue holding sensitive/destructive calls awaiting explicit user approval."""

    def __init__(self) -> None:
        self._items: dict[str, PendingApproval] = {}

    def enqueue(self, call: ToolCallEnvelope, risk_tier: RiskTier) -> PendingApproval:
        req_id = str(uuid.uuid4())
        entry = PendingApproval(
            request_id=req_id,
            call=call,
            risk_tier=risk_tier,
            created_at=datetime.now(UTC),
        )
        self._items[req_id] = entry
        return entry

    def pop(self, request_id: str) -> PendingApproval | None:
        return self._items.pop(request_id, None)

    def list_pending(self) -> list[PendingApproval]:
        return list(self._items.values())

    def __len__(self) -> int:
        return len(self._items)


class KillRequest(BaseModel):
    reason: str = "emergency stop"


def _serialize_pending(entry: PendingApproval) -> dict[str, Any]:
    return {
        "request_id": entry.request_id,
        "call_id": entry.call.call_id,
        "device_id": entry.call.device_id,
        "tool_name": entry.call.tool_name,
        "args": entry.call.args,
        "risk_tier": entry.risk_tier.value,
        "created_at": entry.created_at.isoformat(),
    }


def create_agent_app(
    *,
    dispatcher: WindowsDispatcher,
    approvals: ApprovalService,
    kill_switch: KillSwitch,
    queue: PendingApprovalQueue | None = None,
) -> FastAPI:
    approval_queue = queue or PendingApprovalQueue()
    app = FastAPI(title="Sunflower Windows Agent", version="0.1.0")

    @app.get("/agent/status")
    def agent_status() -> dict[str, Any]:
        return {
            "ok": True,
            "service": "sunflower-windows-agent",
            "kill_switch_engaged": kill_switch.is_engaged,
            "kill_switch_reason": kill_switch.reason,
            "pending_approvals": len(approval_queue),
        }

    @app.post("/agent/execute")
    def execute_call(call: ToolCallEnvelope):
        if kill_switch.is_engaged:
            result = dispatcher.dispatch(call)
            return {"status": "blocked", "result": result.model_dump(mode="json")}

        tier = classify_tool(call.tool_name)
        if tier != RiskTier.SAFE and not call.approval_token:
            entry = approval_queue.enqueue(call, tier)
            from fastapi.responses import JSONResponse

            return JSONResponse(
                status_code=202,
                content={
                    "status": "pending_approval",
                    "request_id": entry.request_id,
                    "risk_tier": tier.value,
                    "tool_name": call.tool_name,
                },
            )

        result = dispatcher.dispatch(call)
        return {"status": "executed", "result": result.model_dump(mode="json")}

    @app.get("/agent/approvals")
    def list_approvals() -> list[dict[str, Any]]:
        return [_serialize_pending(item) for item in approval_queue.list_pending()]

    @app.post("/agent/approvals/{request_id}/approve")
    def approve_request(request_id: str) -> dict[str, Any]:
        entry = approval_queue.pop(request_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="Approval request not found")
        token = approvals.issue(entry.call)
        approved_call = entry.call.model_copy(update={"approval_token": token})
        result = dispatcher.dispatch(approved_call)
        return {
            "status": "approved",
            "request_id": request_id,
            "result": result.model_dump(mode="json"),
        }

    @app.post("/agent/approvals/{request_id}/deny")
    def deny_request(request_id: str) -> dict[str, Any]:
        entry = approval_queue.pop(request_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="Approval request not found")
        return {
            "status": "denied",
            "request_id": request_id,
            "tool_name": entry.call.tool_name,
        }

    @app.post("/agent/kill")
    def engage_kill_switch(req: KillRequest) -> dict[str, Any]:
        kill_switch.trigger(req.reason)
        return {"ok": True, "kill_switch_engaged": True, "reason": req.reason}

    @app.post("/agent/reset")
    def reset_kill_switch() -> dict[str, Any]:
        kill_switch.reset()
        return {"ok": True, "kill_switch_engaged": False}

    return app
