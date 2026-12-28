"""Windows UI Automation helper (UFO-style window & control inspection via pywinauto)."""

from __future__ import annotations

from typing import Any


class WindowsUIAutomation:
    def list_windows(self, limit: int = 40) -> list[dict[str, Any]]:
        from pywinauto import Desktop

        desktop = Desktop(backend="uia")
        results: list[dict[str, Any]] = []
        for win in desktop.windows():
            title = (win.window_text() or "").strip()
            if not title or not win.is_visible():
                continue
            rect = win.rectangle()
            results.append(
                {
                    "title": title[:200],
                    "class_name": win.class_name(),
                    "left": int(rect.left),
                    "top": int(rect.top),
                    "width": int(rect.width()),
                    "height": int(rect.height()),
                }
            )
            if len(results) >= max(1, limit):
                break
        return results
