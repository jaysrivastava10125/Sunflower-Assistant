"""Injectable Windows tool implementations and execution context."""

from __future__ import annotations

import platform
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sunflower_windows_agent.sandbox import resolve_safe_path


def _default_clipboard_get() -> str:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    return result.stdout.rstrip("\r\n")


def _default_clipboard_set(value: str) -> None:
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
        input=value,
        text=True,
        timeout=5,
        check=True,
    )


def _default_app_launcher(exe: str) -> None:
    subprocess.Popen([exe], shell=False)


def _default_shell_runner(command: str) -> str:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return (result.stdout or "") + (result.stderr or "")


@dataclass
class WindowsToolContext:
    allowed_roots: list[Path]
    allowed_apps: dict[str, list[str]]
    clipboard_get: Callable[[], str] = _default_clipboard_get
    clipboard_set: Callable[[str], None] = _default_clipboard_set
    app_launcher: Callable[[str], None] = _default_app_launcher
    shell_runner: Callable[[str], str] = _default_shell_runner


def execute_windows_tool(
    tool_name: str, args: dict[str, Any], ctx: WindowsToolContext
) -> dict[str, Any]:
    if tool_name == "windows.get_system_info":
        return {
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "node": platform.node(),
        }

    if tool_name == "windows.list_study_files":
        raw_root = str(args.get("root", "")) or str(ctx.allowed_roots[0])
        safe_root = resolve_safe_path(raw_root, ctx.allowed_roots)
        if not safe_root.exists() or not safe_root.is_dir():
            raise FileNotFoundError(f"Directory not found: {safe_root}")
        files = sorted(
            str(p) for p in safe_root.rglob("*") if p.is_file()
        )[:200]
        return {"root": str(safe_root), "files": files}

    if tool_name == "windows.read_text_file":
        safe_path = resolve_safe_path(str(args.get("path", "")), ctx.allowed_roots)
        if not safe_path.exists() or not safe_path.is_file():
            raise FileNotFoundError(f"File not found: {safe_path}")
        max_bytes = max(1, min(1_000_000, int(args.get("max_bytes", 16_384))))
        raw = safe_path.read_bytes()
        truncated = len(raw) > max_bytes
        content = raw[:max_bytes].decode("utf-8", errors="replace")
        return {
            "path": str(safe_path),
            "content": content,
            "truncated": truncated,
        }

    if tool_name == "windows.get_clipboard":
        return {"text": ctx.clipboard_get()}

    if tool_name == "windows.set_clipboard":
        text = str(args.get("text", ""))
        ctx.clipboard_set(text)
        return {"ok": True, "length": len(text)}

    if tool_name == "windows.open_allowed_app":
        app_name = str(args.get("app_name", "")).strip().lower()
        exe_list = ctx.allowed_apps.get(app_name)
        if not exe_list:
            raise PermissionError(f"App not in Sunflower allowlist: {app_name}")
        ctx.app_launcher(exe_list[0])
        return {"launched": exe_list[0]}

    if tool_name == "windows.delete_file":
        safe_path = resolve_safe_path(str(args.get("path", "")), ctx.allowed_roots)
        if not safe_path.exists() or not safe_path.is_file():
            raise FileNotFoundError(f"File not found: {safe_path}")
        safe_path.unlink()
        return {"deleted": str(safe_path)}

    if tool_name == "windows.run_shell":
        command = str(args.get("command", "")).strip()
        if not command:
            raise ValueError("Command must not be empty")
        output = ctx.shell_runner(command)
        return {"output": output[:32_768]}

    raise PermissionError(f"Unsupported Windows tool: {tool_name}")
