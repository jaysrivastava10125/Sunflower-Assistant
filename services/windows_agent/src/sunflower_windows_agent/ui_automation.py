"""Fast Win32 window cache + single-call COM UI Automation tree (0.1 s vs 3+ s).

Uses native Windows UIAutomationCore.dll via comtypes (zero extra downloads) with
COINIT_MULTITHREADED so FastAPI worker threads share one MTA safely.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import functools
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import psutil

_CLICKABLE_TYPES = {
    50000: "Button",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50007: "ListItem",
    50011: "MenuItem",
    50013: "RadioButton",
    50019: "TabItem",
    50024: "TreeItem",
    50030: "Document",
    50031: "SplitButton",
}
_TEXT_TYPE = 50020
_TEXT_BOX_TYPES = {"Edit", "Document", "ComboBox"}
_BROWSER_EXES = {"msedge", "chrome", "firefox", "brave", "opera", "vivaldi"}
_APP_EXE_ALIASES = {
    "edge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "brave": "brave",
    "brave browser": "brave",
    "firefox": "firefox",
    "file explorer": "explorer",
    "explorer": "explorer",
    "files": "explorer",
    "settings": "systemsettings",
    "vs code": "code",
    "vscode": "code",
    "code": "code",
    "calculator": "calculatorapp",
    "calc": "calculatorapp",
    "notepad": "notepad",
    "terminal": "windowsterminal",
}

# Name, ControlType, BoundingRectangle, IsOffscreen, IsPassword, LocalizedControlType
_UIA_PROPS = (30005, 30003, 30001, 30022, 30019, 30004)
_CACHE_TTL_S = 15.0

_COM_LOCK = threading.Lock()
_UIA_STATE: dict[str, Any] = {"mod": None, "uia": None, "mta_init": False}


@dataclass(frozen=True)
class UIElement:
    name: str
    type: str
    x: int
    y: int
    width: int = 0
    height: int = 0
    password: bool = False


def _ensure_mta() -> None:
    if sys.platform != "win32" or _UIA_STATE["mta_init"]:
        return
    try:
        cookie = ctypes.c_void_p()
        ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(cookie))  # type: ignore[attr-defined]
    except Exception:
        pass
    _UIA_STATE["mta_init"] = True


def _get_uia() -> tuple[Any, Any]:
    with _COM_LOCK:
        _ensure_mta()
        if _UIA_STATE["uia"] is None:
            import comtypes.client

            mod = comtypes.client.GetModule("UIAutomationCore.dll")
            uia = comtypes.client.CreateObject(
                "{ff48dba4-60ef-4201-aa87-54103eef594e}",
                interface=mod.IUIAutomation,
            )
            _UIA_STATE["mod"] = mod
            _UIA_STATE["uia"] = uia
        return _UIA_STATE["mod"], _UIA_STATE["uia"]


def win32_focus_hwnd(hwnd: int) -> bool:
    """Bring a window to foreground reliably using AttachThreadInput (no flaky Alt trick first)."""
    if sys.platform != "win32" or not hwnd:
        return False
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    me = kernel32.GetCurrentThreadId()
    fg_t = user32.GetWindowThreadProcessId(fg, None)
    tgt_t = user32.GetWindowThreadProcessId(hwnd, None)
    attached = [t for t in {fg_t, tgt_t} if t and t != me]
    for t in attached:
        user32.AttachThreadInput(me, t, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        for t in attached:
            user32.AttachThreadInput(me, t, False)
    time.sleep(0.06)
    if user32.GetForegroundWindow() != hwnd:
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.06)
    return user32.GetForegroundWindow() == hwnd


def _win32_click_at(x: int, y: int, double: bool = False, right: bool = False) -> None:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.025)
    for _ in range(2 if double else 1):
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)


def _win32_type_text(text: str) -> None:
    from sunflower_windows_agent.remote_desktop import Win32InputBackend

    Win32InputBackend().type_text(text)


@functools.lru_cache(maxsize=128)
def _exe_for_pid(pid: int) -> str:
    try:
        return psutil.Process(pid).name().lower().removesuffix(".exe")
    except Exception:
        return ""


def _win32_list_windows(limit: int = 40) -> list[dict[str, Any]]:
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    results: list[dict[str, Any]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        if len(results) >= max(1, limit):
            return False
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        cls_buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls_buf, 64)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        results.append(
            {
                "hwnd": int(hwnd),
                "title": title[:200],
                "class_name": cls_buf.value,
                "exe": _exe_for_pid(int(pid.value)),
                "left": int(rect.left),
                "top": int(rect.top),
                "width": int(rect.right - rect.left),
                "height": int(rect.bottom - rect.top),
            }
        )
        return True

    user32.EnumWindows(each, 0)
    return results


def _read_hwnd_elements_com(
    hwnd: int, include_unnamed: bool = False, max_nodes: int = 400
) -> tuple[list[UIElement], list[str]]:
    """Read visible controls & short text in ONE cached COM BuildUpdatedCache call."""
    mod, uia = _get_uia()
    root_el = uia.ElementFromHandle(hwnd)
    if not root_el:
        return [], []
    req = uia.CreateCacheRequest()
    for prop_id in _UIA_PROPS:
        req.AddProperty(prop_id)
    req.TreeScope = mod.TreeScope_Subtree
    offscreen_cond = uia.CreatePropertyCondition(30022, False)
    req.TreeFilter = uia.CreateAndCondition(uia.RawViewCondition, offscreen_cond)

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    wrect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wrect))
    cls_buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, cls_buf, 64)
    is_browser = cls_buf.value == "Chrome_WidgetWin_1"

    els: list[UIElement] = []
    web_els: list[UIElement] = []
    texts: list[str] = []

    try:
        updated = root_el.BuildUpdatedCache(req)
        stack: list[tuple[Any, bool]] = [(updated, False)]
        while stack and (len(els) + len(web_els) < max_nodes):
            el, in_page = stack.pop()
            ctype = int(el.CachedControlType)
            rect = el.CachedBoundingRectangle
            cx = (int(rect.left) + int(rect.right)) // 2
            cy = (int(rect.top) + int(rect.bottom)) // 2
            rw = int(rect.right) - int(rect.left)
            rh = int(rect.bottom) - int(rect.top)
            on_screen = (
                rw > 0
                and rh > 0
                and wrect.left <= cx <= wrect.right
                and wrect.top <= cy <= wrect.bottom
            )
            in_page = in_page or (ctype == 50030 and on_screen)
            name = (el.CachedName or "").strip()
            local_type = (el.CachedLocalizedControlType or "").strip().lower()
            is_heading = ctype == _TEXT_TYPE and local_type == "heading"

            if (
                not is_browser
                and ctype == _TEXT_TYPE
                and name
                and len(name) <= 120
                and len(texts) < 15
                and any(c.isalnum() for c in name)
                and name not in texts
            ):
                texts.append(name)

            kind = "Heading" if is_heading else _CLICKABLE_TYPES.get(ctype, "")
            if (
                kind
                and on_screen
                and (name or (include_unnamed and not is_heading))
                and not (is_browser and ctype == 50030)
            ):
                is_pwd = ctype == 50004 and bool(el.CachedIsPassword)
                item = UIElement(
                    name=name[:80],
                    type=kind,
                    x=cx,
                    y=cy,
                    width=rw,
                    height=rh,
                    password=is_pwd,
                )
                target_list = web_els if in_page else els
                if not name or not (target_list and target_list[-1].name == item.name):
                    target_list.append(item)
                elif not is_heading:
                    target_list[-1] = item

            kids = el.GetCachedChildren()
            if kids:
                for i in range(kids.Length - 1, -1, -1):
                    stack.append((kids.GetElement(i), in_page))
    except Exception:
        pass

    return web_els + els, texts


class WindowsUIAutomation:
    """Fast Win32 + cached single-call UI Automation helper."""

    def __init__(
        self,
        *,
        window_finder: Callable[[str], tuple[int, str] | None] | None = None,
        element_reader: Callable[[int, bool], tuple[list[UIElement], list[str]]] | None = None,
        browser_windows_fn: Callable[[], list[int]] | None = None,
        click_fn: Callable[..., None] | None = None,
        focus_fn: Callable[[int], bool] | None = None,
        type_fn: Callable[[str], None] | None = None,
    ) -> None:
        self._window_finder = window_finder
        self._element_reader = element_reader
        self._browser_windows_fn = browser_windows_fn
        self._click_fn = click_fn or _win32_click_at
        self._focus_fn = focus_fn or win32_focus_hwnd
        self._type_fn = type_fn or _win32_type_text
        self._hwnd_cache: dict[str, tuple[int, str]] = {}
        self._el_cache: dict[int, tuple[float, list[UIElement], list[str]]] = {}
        self._shown: dict[int, list[UIElement]] = {}
        self.last_uia_ms: int = 0

    def list_windows(self, limit: int = 40) -> list[dict[str, Any]]:
        return _win32_list_windows(limit=limit)

    def _default_find_window(self, app: str, *, min_rank: int = 1) -> tuple[int, str] | None:
        if sys.platform != "win32":
            return None
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        want = (app or "").strip().lower().removesuffix(".exe")
        if not want or want in {"active", "current", "this"}:
            fg = int(user32.GetForegroundWindow())
            if fg:
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(fg, buf, 256)
                return (fg, buf.value.strip())
            return None

        if min_rank == 1 and want in self._hwnd_cache:
            cached_hwnd, cached_title = self._hwnd_cache[want]
            if user32.IsWindow(cached_hwnd) and user32.IsWindowVisible(cached_hwnd):
                return (cached_hwnd, cached_title)

        alias = _APP_EXE_ALIASES.get(want, want)
        fg = int(user32.GetForegroundWindow())
        best: tuple[int, int, str] | None = None
        for win in _win32_list_windows(limit=80):
            title = str(win["title"])
            if "sunflower — neural hud" in title.lower():
                continue
            tl = title.lower()
            exe = str(win.get("exe", ""))
            exe_hit = exe == alias or bool(alias and alias in exe)
            rank = (
                4 if exe_hit and want in tl else
                3 if tl == want else
                2 if exe_hit else
                1 if want in tl else
                0
            )
            if rank >= min_rank and (
                best is None
                or rank > best[0]
                or (rank == best[0] and int(win["hwnd"]) == fg)
            ):
                best = (rank, int(win["hwnd"]), title)
        if best is None:
            return None
        res = (best[1], best[2])
        if min_rank == 1:
            self._hwnd_cache[want] = res
        return res

    def _find_window(self, app: str, *, min_rank: int = 1) -> tuple[int, str] | None:
        if self._window_finder is not None:
            return self._window_finder(app)
        return self._default_find_window(app, min_rank=min_rank)

    def focus_window(self, title_or_app: str, *, min_rank: int = 1) -> str:
        found = self._find_window(title_or_app, min_rank=min_rank)
        if found is None:
            raise FileNotFoundError(f"No open window matching '{title_or_app}'")
        hwnd, title = found
        self._focus_fn(hwnd)
        return title

    def find_running_app(self, app_name: str) -> tuple[int, str] | None:
        """Match an app's own running window (never a browser tab just mentioning it)."""
        return self._find_window(app_name, min_rank=2)

    def _read_elements(
        self, hwnd: int, *, fresh: bool = False, include_unnamed: bool = False
    ) -> tuple[list[UIElement], list[str], bool]:
        t0 = time.perf_counter()
        now = time.monotonic()
        if not fresh and not include_unnamed and hwnd in self._el_cache:
            ts, els, texts = self._el_cache[hwnd]
            if (now - ts) < _CACHE_TTL_S:
                self.last_uia_ms = int((time.perf_counter() - t0) * 1000)
                return els, texts, True

        if self._element_reader is not None:
            els, texts = self._element_reader(hwnd, include_unnamed)
        else:
            els, texts = _read_hwnd_elements_com(hwnd, include_unnamed=include_unnamed)

        if not include_unnamed:
            self._el_cache[hwnd] = (now, els, texts)
        self.last_uia_ms = int((time.perf_counter() - t0) * 1000)
        return els, texts, False

    def raw_elements(
        self, app: str = "", *, fresh: bool = True, include_unnamed: bool = True, limit: int = 150
    ) -> tuple[int, str, list[UIElement]] | None:
        found = self._find_window(app)
        if found is None:
            return None
        hwnd, title = found
        els, _, _ = self._read_elements(hwnd, fresh=fresh, include_unnamed=include_unnamed)
        return hwnd, title, [e for e in els if e.type != "Heading"][:limit]

    def snapshot_elements(
        self, app: str = "", *, fresh: bool = False, limit: int = 120
    ) -> dict[str, Any]:
        found = self._find_window(app)
        if found is None:
            return {"ok": False, "error": f"No open window matching '{app or 'active'}'"}
        hwnd, title = found
        els, texts, cached = self._read_elements(hwnd, fresh=fresh)
        shown = els[: max(1, limit)]
        self._shown[hwnd] = shown
        return {
            "ok": True,
            "hwnd": hwnd,
            "window": title,
            "cached": cached,
            "uia_ms": self.last_uia_ms,
            "has_password": any(e.password for e in els),
            "elements": [f"#{i} {e.type} {e.name[:60]}" for i, e in enumerate(shown, 1)],
            "text": texts,
        }

    def _resolve_element(
        self, hwnd: int, *, id: int | None = None, name: str = ""
    ) -> tuple[UIElement | None, str]:
        if id is not None:
            shown = self._shown.get(hwnd) or []
            if not isinstance(id, int) or id < 1 or id > len(shown):
                return None, f"No element #{id}. Call desktop_elements first."
            was = shown[id - 1]
            fresh_els, _, _ = self._read_elements(hwnd, fresh=True)
            match = next(
                (
                    e for e in fresh_els
                    if (e.name, e.type) == (was.name, was.type)
                    and abs(e.x - was.x) <= 12
                    and abs(e.y - was.y) <= 12
                ),
                None,
            )
            if match is None:
                return None, f"Element #{id} '{was.name}' changed or moved. Call desktop_elements again."
            return match, ""

        want = (name or "").strip().lower()
        if not want:
            return None, "Provide element id or name."
        for fresh in (False, True):
            els, _, _ = self._read_elements(hwnd, fresh=fresh)
            exact = None
            partial = None
            for e in els:
                lbl = e.name.strip().lower()
                if lbl == want:
                    exact = e
                    break
                if want in lbl and (partial is None or len(lbl) < len(partial.name)):
                    partial = e
            if exact or (partial and fresh):
                return (exact or partial), ""
        return None, f"Element '{name}' not found."

    def click_element(
        self,
        *,
        id: int | None = None,
        name: str = "",
        app: str = "",
        double: bool = False,
        right: bool = False,
    ) -> dict[str, Any]:
        found = self._find_window(app)
        if found is None:
            return {"ok": False, "error": f"No open window matching '{app or 'active'}'"}
        hwnd, title = found
        el, err = self._resolve_element(hwnd, id=id, name=name)
        if el is None:
            return {"ok": False, "error": err}
        self._focus_fn(hwnd)
        self._click_fn(el.x, el.y, double=double, right=right)
        return {"ok": True, "window": title, "clicked": el.name, "x": el.x, "y": el.y}

    def type_in_element(
        self,
        text: str,
        *,
        id: int | None = None,
        field: str = "",
        app: str = "",
    ) -> dict[str, Any]:
        if re.search(r"pass(?:word|code)|\bpin\b|\botp\b|\bcvv\b|card number", field or "", re.I):
            return {"ok": False, "error": "Refused to type into a password or sensitive field."}
        found = self._find_window(app)
        if found is None:
            return {"ok": False, "error": f"No open window matching '{app or 'active'}'"}
        hwnd, title = found
        els, _, _ = self._read_elements(hwnd, fresh=True)
        if id is not None or field:
            el, err = self._resolve_element(hwnd, id=id, name=field)
            if el is None:
                return {"ok": False, "error": err}
            if el.password:
                return {"ok": False, "error": "Refused to type into a password field."}
            self._focus_fn(hwnd)
            self._click_fn(el.x, el.y)
        else:
            if any(e.password for e in els):
                return {"ok": False, "error": "Password field detected in window — refused to blind-type."}
            self._focus_fn(hwnd)
        self._type_fn(text[:1024])
        return {"ok": True, "window": title, "typed_length": min(len(text), 1024)}

    def _default_browser_windows(self) -> list[int]:
        return [
            int(w["hwnd"])
            for w in _win32_list_windows(limit=60)
            if str(w.get("exe", "")) in _BROWSER_EXES
        ]

    def switch_to_tab(self, url: str) -> bool:
        """Jump to an open browser tab matching the site host instead of opening duplicates."""
        parsed = urlparse(url if "://" in url else f"https://{url}")
        if parsed.path not in ("", "/"):
            return False
        host = (parsed.hostname or "").lower().removeprefix("www.")
        site_token = host.split(".")[0]
        if len(site_token) < 3:
            return False
        hwnds = (
            self._browser_windows_fn()
            if self._browser_windows_fn is not None
            else self._default_browser_windows()
        )
        for hwnd in hwnds:
            els, _, _ = self._read_elements(hwnd, fresh=True)
            for e in els:
                if e.type == "TabItem" and site_token in e.name.lower():
                    self._focus_fn(hwnd)
                    self._click_fn(e.x, e.y)
                    return True
        return False


_SHARED_UIA = WindowsUIAutomation()


def get_shared_uia() -> WindowsUIAutomation:
    return _SHARED_UIA
