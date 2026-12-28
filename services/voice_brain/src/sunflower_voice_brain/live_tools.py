"""Async tool bridge connecting Sunflower's voice brain to the Windows agent RPC server."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx


class SunflowerLiveToolkit:
    """Executes safe Windows/study tools immediately and queues risky ones for approval."""

    def __init__(
        self,
        *,
        agent_client: httpx.AsyncClient,
        device_id: str = "windows-local",
    ) -> None:
        self._client = agent_client
        self._device_id = device_id

    async def _call_agent(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "call_id": f"voice-{int(datetime.now(UTC).timestamp() * 1000)}",
            "device_id": self._device_id,
            "tool_name": tool_name,
            "args": args,
            "requested_at": datetime.now(UTC).isoformat(),
        }
        response = await self._client.post("/agent/execute", json=payload)
        body = response.json()

        if response.status_code == 202 or body.get("status") == "pending_approval":
            return {
                "ok": False,
                "status": "pending_approval",
                "request_id": body.get("request_id"),
                "risk_tier": body.get("risk_tier"),
                "spoken_hint": (
                    f"I queued {tool_name} for your approval on the Sunflower console. "
                    "Tap Approve when you want me to run it."
                ),
            }

        result = body.get("result") or {}
        output = result.get("output") or {}
        if result.get("ok"):
            return {"ok": True, "status": "executed", **output}
        return {
            "ok": False,
            "status": body.get("status", "failed"),
            "error": result.get("error", "execution_failed"),
        }

    async def list_study_files(self, root: str = "") -> dict[str, Any]:
        return await self._call_agent("windows.list_study_files", {"root": root})

    async def read_study_file(self, path: str, max_bytes: int = 16_384) -> dict[str, Any]:
        return await self._call_agent(
            "windows.read_text_file", {"path": path, "max_bytes": max_bytes}
        )

    async def get_clipboard(self) -> dict[str, Any]:
        return await self._call_agent("windows.get_clipboard", {})

    async def set_clipboard(self, text: str) -> dict[str, Any]:
        return await self._call_agent("windows.set_clipboard", {"text": text})

    async def open_app(self, app_name: str) -> dict[str, Any]:
        return await self._call_agent("windows.open_allowed_app", {"app_name": app_name})
