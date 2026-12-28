"""Async tool bridge connecting Sunflower's voice brain to the Windows agent RPC server."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx


class SunflowerLiveToolkit:
    """Executes permitted Windows voice commands immediately; file deletion stays approval-gated."""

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
                    "Tap Approve when you want me to delete it."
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

    async def get_system_info(self) -> dict[str, Any]:
        return await self._call_agent("windows.get_system_info", {})

    async def list_windows(self) -> dict[str, Any]:
        return await self._call_agent("windows.list_windows", {})

    async def desktop_elements(self, app: str = "", fresh: bool = False) -> dict[str, Any]:
        return await self._call_agent("windows.desktop_elements", {"app": app, "fresh": fresh})

    async def desktop_click(
        self,
        id: int | None = None,
        name: str = "",
        app: str = "",
        double: bool = False,
        right: bool = False,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"name": name, "app": app, "double": double, "right": right}
        if id is not None:
            args["id"] = int(id)
        return await self._call_agent("windows.desktop_click", args)

    async def desktop_type(
        self,
        text: str,
        id: int | None = None,
        field: str = "",
        app: str = "",
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"text": text, "field": field, "app": app}
        if id is not None:
            args["id"] = int(id)
        return await self._call_agent("windows.desktop_type", args)

    async def point_screen(self, target: str, monitor_index: int = 1) -> dict[str, Any]:
        response = await self._client.post(
            "/agent/screen/point",
            json={"target": target, "monitor_index": monitor_index},
        )
        body = response.json() if response.content else {}
        if response.status_code == 200 and body.get("ok"):
            return body
        return {
            "ok": False,
            "status": f"http_{response.status_code}",
            "error": body.get("detail", "point_failed"),
        }

    async def focus_window(self, title: str) -> dict[str, Any]:
        return await self._call_agent("windows.focus_window", {"title": title})

    async def open_url(self, url: str, browser: str = "") -> dict[str, Any]:
        return await self._call_agent("windows.open_url", {"url": url, "browser": browser})

    async def search_web(self, query: str, browser: str = "") -> dict[str, Any]:
        return await self._call_agent("windows.search_web", {"query": query, "browser": browser})

    async def open_app(self, app_name: str) -> dict[str, Any]:
        return await self._call_agent("windows.open_allowed_app", {"app_name": app_name})

    async def press_hotkey(self, name: str) -> dict[str, Any]:
        return await self._call_agent("windows.press_hotkey", {"name": name})

    async def type_text(self, text: str) -> dict[str, Any]:
        return await self._call_agent("windows.type_text", {"text": text})

    async def run_shell(self, command: str) -> dict[str, Any]:
        return await self._call_agent("windows.run_shell", {"command": command})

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

    async def read_screen(
        self,
        question: str = "Describe what is currently on screen, including key text, errors, open tabs, and clickable UI buttons with normalized (x, y) coordinates.",
    ) -> dict[str, Any]:
        response = await self._client.post(
            "/agent/screen/analyze",
            json={"question": question, "monitor_index": 1, "max_width": 960, "quality": 60},
        )
        if response.status_code == 403:
            return {
                "ok": False,
                "status": "screen_share_disabled",
                "spoken_hint": "Screen sharing is off right now. Click Share Screen on the Sunflower console so I can see your screen.",
            }
        if response.status_code == 423:
            return {
                "ok": False,
                "status": "kill_switch_engaged",
                "spoken_hint": "The kill switch is engaged, so I cannot read the screen right now.",
            }
        body = response.json()
        if response.status_code == 200 and body.get("ok"):
            return body
        return {"ok": False, "status": "failed", "error": body.get("detail", "vision_failed")}

    async def click_screen(
        self,
        x: float,
        y: float,
        button: str = "left",
        double: bool = False,
    ) -> dict[str, Any]:
        kind = "double_click" if double else ("right_click" if button == "right" else "click")
        response = await self._client.post(
            "/agent/remote/input",
            json={
                "kind": kind,
                "x": max(0.0, min(1.0, float(x))),
                "y": max(0.0, min(1.0, float(y))),
                "button": button,
            },
        )
        if response.status_code == 200:
            return {"ok": True, "kind": kind, "x": x, "y": y}
        body = response.json() if response.content else {}
        return {"ok": False, "error": body.get("detail", f"http_{response.status_code}")}
