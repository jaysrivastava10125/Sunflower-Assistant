"""FastAPI local RPC server wrapping WindowsDispatcher, approvals, screen stream, and remote input."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from sunflower_protocol import RiskTier, ToolCallEnvelope
from sunflower_protocol.safety import ApprovalService, KillSwitch, classify_tool
from sunflower_windows_agent.dispatcher import WindowsDispatcher
from sunflower_windows_agent.remote_desktop import (
    InputInjector,
    MonitorRect,
    RemoteInputEvent,
    ScreenCapturer,
    analyze_screen_with_gemini,
    pick_tag_with_gemini,
)
from sunflower_windows_agent.ui_automation import get_shared_uia
from sunflower_windows_agent.wake_listener import LocalWakeWordService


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


class WakeStartRequest(BaseModel):
    device_index: int | None = None
    wake_name: str = "sunflower"


class ScreenShareRequest(BaseModel):
    enabled: bool


class ScreenAnalyzeRequest(BaseModel):
    question: str = "Describe what is on screen right now."
    monitor_index: int = 1
    max_width: int = 960
    quality: int = 60


class ScreenPointRequest(BaseModel):
    target: str
    monitor_index: int = 1
    app: str = ""


class FastCommandRequest(BaseModel):
    text: str
    device_id: str = "windows-local"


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
    screen_capturer: Any | None = None,
    input_injector: Any | None = None,
    ui_automation: Any | None = None,
    wake_service: Any | None = None,
    vision_analyzer: Any | None = None,
    ocr_reader: Any | None = None,
    tag_vision_fn: Any | None = None,
    remote_control_enabled: bool = False,
) -> FastAPI:
    approval_queue = queue or PendingApprovalQueue()
    capturer = screen_capturer or ScreenCapturer()
    injector = input_injector or InputInjector()
    uia = ui_automation or get_shared_uia()
    waker = wake_service if wake_service is not None else LocalWakeWordService()
    analyzer = vision_analyzer or analyze_screen_with_gemini
    ocr_fn = ocr_reader
    tag_fn = tag_vision_fn or pick_tag_with_gemini
    share_state = {"enabled": False}
    last_timings: dict[str, int] = {
        "wake_ms": 0,
        "fast_match_ms": 0,
        "uia_ms": 0,
        "ocr_ms": 0,
        "vision_ms": 0,
    }
    app = FastAPI(title="Sunflower Windows Agent", version="0.5.0")

    def _run_fast_text(text: str, device_id: str = "windows-local") -> dict[str, Any]:
        import time as _time

        t0 = _time.perf_counter()
        from sunflower_voice_brain.fast_commands import (
            format_fast_reply,
            match_fast_command,
            split_eager_open,
        )

        matched = match_fast_command(text)
        if matched is None:
            # Eager first step for "open Brave and <rest>" (runs open immediately before LLM).
            eager, rest = split_eager_open(text)
            if eager is None:
                last_timings["fast_match_ms"] = int((_time.perf_counter() - t0) * 1000)
                return {"matched": False}
            tool_name, args = eager
            call = ToolCallEnvelope(
                call_id=f"eager-{uuid.uuid4().hex[:8]}",
                device_id=device_id,
                tool_name=tool_name,
                args=args,
                requested_at=datetime.now(UTC),
            )
            result = dispatcher.dispatch(call)
            last_timings["fast_match_ms"] = int((_time.perf_counter() - t0) * 1000)
            return {
                "matched": False,
                "eager_executed": True,
                "tool_name": tool_name,
                "reply": format_fast_reply(tool_name, args, result.output),
                "remainder": rest,
                "result": result.model_dump(mode="json"),
            }

        tool_name, args = matched
        if tool_name == "local.say":
            reply = format_fast_reply(tool_name, args)
            last_timings["fast_match_ms"] = int((_time.perf_counter() - t0) * 1000)
            return {
                "matched": True,
                "tool_name": tool_name,
                "reply": reply,
                "result": {
                    "call_id": f"local-{uuid.uuid4().hex[:8]}",
                    "ok": True,
                    "risk_tier": RiskTier.SAFE.value,
                    "output": {"text": reply},
                    "error": None,
                    "executed_at": datetime.now(UTC).isoformat(),
                },
            }

        call = ToolCallEnvelope(
            call_id=f"fast-{uuid.uuid4().hex[:8]}",
            device_id=device_id,
            tool_name=tool_name,
            args=args,
            requested_at=datetime.now(UTC),
        )
        result = dispatcher.dispatch(call)
        last_timings["fast_match_ms"] = int((_time.perf_counter() - t0) * 1000)
        return {
            "matched": True,
            "tool_name": tool_name,
            "reply": format_fast_reply(tool_name, args, result.output),
            "result": result.model_dump(mode="json"),
        }

    if hasattr(waker, "set_on_command"):
        def _handle_wake_command(_cmd_id: int, _phrase: str, command: str) -> dict[str, Any] | None:
            if kill_switch.is_engaged:
                return None
            return _run_fast_text(command, device_id="windows-local")

        waker.set_on_command(_handle_wake_command)

    def _resolve_monitor(monitor_index: int) -> MonitorRect:
        monitors = capturer.list_monitors()
        if not monitors:
            raise HTTPException(status_code=503, detail="No monitors available")
        for m in monitors:
            if m.index == monitor_index:
                return m
        return monitors[0]

    @app.get("/agent/status")
    def agent_status() -> dict[str, Any]:
        if hasattr(uia, "last_uia_ms"):
            last_timings["uia_ms"] = int(uia.last_uia_ms)
        return {
            "ok": True,
            "service": "sunflower-windows-agent",
            "kill_switch_engaged": kill_switch.is_engaged,
            "kill_switch_reason": kill_switch.reason,
            "pending_approvals": len(approval_queue),
            "remote_control_enabled": remote_control_enabled,
            "screen_share_enabled": share_state["enabled"],
            "timings_ms": dict(last_timings),
        }

    @app.post("/agent/execute")
    def execute_call(call: ToolCallEnvelope):
        if kill_switch.is_engaged:
            result = dispatcher.dispatch(call)
            return {"status": "blocked", "result": result.model_dump(mode="json")}

        tier = classify_tool(call.tool_name)
        if tier != RiskTier.SAFE and not call.approval_token:
            entry = approval_queue.enqueue(call, tier)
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

    @app.get("/agent/screen/monitors")
    def list_monitors() -> list[dict[str, Any]]:
        return [asdict(m) for m in capturer.list_monitors()]

    @app.get("/agent/screen/share")
    def get_screen_share() -> dict[str, Any]:
        return {"enabled": share_state["enabled"]}

    @app.post("/agent/screen/share")
    def set_screen_share(req: ScreenShareRequest) -> dict[str, Any]:
        share_state["enabled"] = bool(req.enabled)
        return {"enabled": share_state["enabled"]}

    @app.post("/agent/screen/analyze")
    def analyze_screen(req: ScreenAnalyzeRequest) -> dict[str, Any]:
        if kill_switch.is_engaged:
            raise HTTPException(status_code=423, detail="kill_switch_engaged")
        if not share_state["enabled"]:
            raise HTTPException(
                status_code=403,
                detail="screen_share_disabled",
            )
        monitor = _resolve_monitor(req.monitor_index)
        jpeg = capturer.capture_jpeg(
            monitor_index=monitor.index,
            max_width=req.max_width,
            quality=req.quality,
        )
        import time as _time

        t_vis = _time.perf_counter()
        try:
            result = analyzer(jpeg, req.question)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        last_timings["vision_ms"] = int((_time.perf_counter() - t_vis) * 1000)
        return {
            "ok": True,
            "monitor": monitor.index,
            "vision_ms": last_timings["vision_ms"],
            **result,
        }

    @app.post("/agent/screen/point")
    def point_on_screen(req: ScreenPointRequest) -> dict[str, Any]:
        """Locate target on screen: local Windows OCR first, then Set-of-Marks tag lookup."""
        import re as _re
        import time as _time
        from io import BytesIO

        from PIL import Image

        from sunflower_windows_agent.screen_text import (
            asks_for_secret,
            draw_set_of_marks,
            find_text_matches,
            ocr_image,
        )

        if kill_switch.is_engaged:
            raise HTTPException(status_code=423, detail="kill_switch_engaged")
        target = req.target.strip()
        if not target:
            raise HTTPException(status_code=400, detail="target must not be empty")

        monitor = _resolve_monitor(req.monitor_index)
        jpeg_raw = capturer.capture_jpeg(
            monitor_index=monitor.index, max_width=monitor.width, quality=85
        )
        img = Image.open(BytesIO(jpeg_raw)).convert("RGB")

        t_ocr = _time.perf_counter()
        lines = (ocr_fn or ocr_image)(img) or []
        last_timings["ocr_ms"] = int((_time.perf_counter() - t_ocr) * 1000)
        hits = find_text_matches(lines, target)
        if hits:
            hx, hy, label = hits[0]
            return {
                "ok": True,
                "method": "ocr_local",
                "label": label,
                "x": round(hx / max(1.0, float(img.width)), 4),
                "y": round(hy / max(1.0, float(img.height)), 4),
                "ocr_ms": last_timings["ocr_ms"],
            }

        # Cloud Set-of-Marks fallback: enforce Share Screen privacy & password protection.
        if not share_state["enabled"]:
            raise HTTPException(status_code=403, detail="screen_share_disabled")

        raw_info = uia.raw_elements(req.app, fresh=True, include_unnamed=True, limit=150) if hasattr(uia, "raw_elements") else None
        marks = raw_info[2] if raw_info else []
        if any(getattr(e, "password", False) for e in marks) or asks_for_secret(lines):
            raise HTTPException(
                status_code=403,
                detail="Password field detected on screen — screenshot upload blocked.",
            )
        if not marks:
            return {"ok": False, "error": "No clickable controls found to tag."}

        marked_jpeg = draw_set_of_marks(
            img,
            marks,
            box=(monitor.left, monitor.top, monitor.left + monitor.width, monitor.top + monitor.height),
        )
        t_vis = _time.perf_counter()
        try:
            reply = str(tag_fn(marked_jpeg, target) or "")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        last_timings["vision_ms"] = int((_time.perf_counter() - t_vis) * 1000)

        m = _re.search(r"\d+", reply)
        if not m:
            return {"ok": False, "error": f"Target '{target}' not found on screen."}
        idx = int(m.group(0))
        if idx < 1 or idx > len(marks):
            return {"ok": False, "error": f"Tag #{idx} out of range."}
        chosen = marks[idx - 1]
        norm_x = round((float(chosen.x) - monitor.left) / max(1.0, float(monitor.width)), 4)
        norm_y = round((float(chosen.y) - monitor.top) / max(1.0, float(monitor.height)), 4)
        return {
            "ok": True,
            "method": "set_of_marks",
            "tag": idx,
            "label": getattr(chosen, "name", ""),
            "x": norm_x,
            "y": norm_y,
            "vision_ms": last_timings["vision_ms"],
        }

    @app.post("/agent/fast-command")
    def execute_fast_command(req: FastCommandRequest) -> dict[str, Any]:
        if kill_switch.is_engaged:
            raise HTTPException(status_code=423, detail="kill_switch_engaged")
        return _run_fast_text(req.text, device_id=req.device_id)

    @app.get("/agent/screen/frame")
    def get_screen_frame(monitor: int = 1, max_width: int = 960, quality: int = 60) -> Response:
        if kill_switch.is_engaged:
            raise HTTPException(status_code=423, detail="kill_switch_engaged")
        jpeg = capturer.capture_jpeg(monitor_index=monitor, max_width=max_width, quality=quality)
        return Response(content=jpeg, media_type="image/jpeg")

    @app.websocket("/agent/screen/ws")
    async def stream_screen(
        websocket: WebSocket, monitor: int = 1, fps: float = 1.0, max_width: int = 640
    ) -> None:
        await websocket.accept()
        delay = 1.0 / max(0.5, min(15.0, fps))
        try:
            while True:
                if kill_switch.is_engaged:
                    await websocket.close(code=1008, reason="kill_switch_engaged")
                    return
                frame = await asyncio.to_thread(
                    capturer.capture_jpeg, monitor, max_width, 60
                )
                await websocket.send_bytes(frame)
                await asyncio.sleep(delay)
        except WebSocketDisconnect:
            return
        except Exception:
            return

    @app.post("/agent/remote/input")
    def send_remote_input(event: RemoteInputEvent) -> dict[str, Any]:
        if kill_switch.is_engaged:
            raise HTTPException(status_code=423, detail="kill_switch_engaged")
        if not remote_control_enabled:
            raise HTTPException(
                status_code=403,
                detail="Remote input disabled; set SUNFLOWER_REMOTE_CONTROL=true in .env to enable",
            )
        monitor = _resolve_monitor(event.monitor_index)
        try:
            injector.apply(event, monitor)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "kind": event.kind}

    @app.get("/agent/windows")
    def list_windows() -> list[dict[str, Any]]:
        if kill_switch.is_engaged:
            raise HTTPException(status_code=423, detail="kill_switch_engaged")
        return uia.list_windows()

    @app.get("/agent/wake/devices")
    def wake_devices() -> list[dict[str, Any]]:
        return waker.list_devices() if hasattr(waker, "list_devices") else []

    @app.get("/agent/wake/status")
    def wake_status() -> dict[str, Any]:
        return waker.status()

    @app.post("/agent/wake/start")
    def wake_start(req: WakeStartRequest | None = None) -> dict[str, Any]:
        if kill_switch.is_engaged:
            raise HTTPException(status_code=423, detail="kill_switch_engaged")
        dev_idx = req.device_index if req is not None else None
        wname = req.wake_name if req is not None else "sunflower"
        try:
            waker.start(device_index=dev_idx, wake_name=wname)
        except TypeError:
            waker.start()
        return waker.status()

    @app.post("/agent/wake/stop")
    def wake_stop() -> dict[str, Any]:
        waker.stop()
        return waker.status()

    @app.websocket("/agent/wake/ws")
    async def wake_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        init_st = waker.status()
        last_seen = int(init_st.get("last_wake_id", 0))
        last_cmd_seen = int(init_st.get("last_command_id", 0))
        try:
            while True:
                st = waker.status()
                await websocket.send_json({"type": "wake.status", **st})
                cur_cmd_id = int(st.get("last_command_id", 0))
                if cur_cmd_id > last_cmd_seen:
                    last_cmd_seen = cur_cmd_id
                    last_timings["wake_ms"] = int(st.get("last_wake_ms", 0))
                    await websocket.send_json(
                        {
                            "type": "wake.command",
                            "command_id": cur_cmd_id,
                            "phrase": st.get("last_phrase", "hey sunflower"),
                            "command": st.get("last_command", ""),
                            "tool_name": st.get("last_tool", ""),
                            "reply": st.get("last_reply", "Done."),
                            "wake_ms": int(st.get("last_wake_ms", 0)),
                            "matched": True,
                        }
                    )
                cur_id = int(st.get("last_wake_id", 0))
                if cur_id > last_seen:
                    last_seen = cur_id
                    last_timings["wake_ms"] = int(st.get("last_wake_ms", 0))
                    await websocket.send_json(
                        {
                            "type": "wake.detected",
                            "wake_id": cur_id,
                            "phrase": st.get("last_phrase", "hey sunflower"),
                            "initial_command": st.get("last_initial_command", ""),
                            "wake_ms": int(st.get("last_wake_ms", 0)),
                        }
                    )
                await asyncio.sleep(0.04)
        except WebSocketDisconnect:
            return
        except Exception:
            return

    return app


def warmup_background() -> None:
    """Pre-import heavy modules off-thread so the first voice/screen request has no cold lag."""
    import threading

    def _load() -> None:
        for mod in ("mss", "PIL.Image", "comtypes.client", "vosk", "sounddevice", "google.genai"):
            try:
                __import__(mod)
            except Exception:
                pass

    threading.Thread(target=_load, name="sunflower-warmup", daemon=True).start()
