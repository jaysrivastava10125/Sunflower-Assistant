# Sunflower Speed & Efficiency Plan (Learned from OpenUltron)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut Sunflower's spoken PC command latency from multi-second cloud round-trips to ~50–250 ms, replace slow screenshot-first clicking with a 0.1 s cached Windows UI Automation tree + Set-of-Marks fallback, and reduce RAM/startup overhead on this Iris Xe laptop — while preserving native `gemini-live-1` speech-to-speech, strict `"Hey {room name}"` privacy, and Kill-Switch-only safety (file deletion gated).

**Architecture:** Study of `codeWithNitish01/OpenUltron` (`D:\sunflower-tools\tmp\OpenUltron`) showed its speed does **not** come from faster AI models — it comes from skipping the LLM and screenshots whenever possible. We keep Sunflower's stronger `gemini-live-1` + LiveKit Cloud core for conversation, Hindi/English prosody, 1–2 hour study continuity, and cellular remote control, and graft OpenUltron's five verified fast-path layers onto `services/windows_agent`, `services/voice_brain`, and `services/control_api/ui`.

**Tech Stack:** Existing Python 3.12 (`D:\idea format\.venv`), FastAPI, Vosk (`vosk-model-small-en-us-0.15`), `sounddevice`, Win32 `ctypes` (`user32` / `ole32`), `uiautomation` (or `comtypes` COM `IUIAutomation`), `mss` + Pillow, Windows built-in `Windows.Media.Ocr` (`ocr.ps1`), `gemini-3.5-flash-lite` (fallback only), `gemini-live-1`, LiveKit WebRTC.

**Spec:** User request to study `https://github.com/codeWithNitish01/OpenUltron` and produce a concrete plan explaining how to make Sunflower faster and more efficient (`plans/01-sunflower-master-plan.md`, `plans/05-sunflower-remaining-phases.md`).

## Global Constraints

- **Downloads strictly on `D:\` drive** (`D:\idea format\.venv`, `D:\sunflower-tools\*`). Zero heavy local LLMs (Ollama `qwen3.5:2b` needs ~2.7 GB VRAM/RAM; this laptop has Intel Iris Xe, no CUDA, ~2.8 GB free RAM).
- **Strict wake privacy:** Zero microphone audio leaves the PC before `"Hey {room name}"` is recognized locally by Vosk.
- **Unified single mode:** Keep one seamless Sunflower experience (no separate Pilot/Study mode toggles required from the user).
- **Safety policy:** Kill-Switch-only for everyday/PC actions (`RiskTier.SAFE`). Strictly keep `windows.delete_file` `RiskTier.DESTRUCTIVE` (approval required), keep `_DELETE_COMMAND_PATTERN` blocking deletes in `run_shell`, and block typing into `IsPassword=True` controls or sending screenshots containing password fields.
- **Hardware baseline:** Intel i5-1240P, 15.7 GB RAM (~2.8 GB free), Intel Iris Xe integrated GPU, no NVIDIA GPU.

## Review Focus

1. **Multi-word wake + command vs bare wake:** `"Hey Friday open YouTube"` must execute `open_url` locally in <250 ms without connecting to LiveKit, while bare `"Hey Friday"` or `"Hey Friday explain photosynthesis"` must fall straight into live voice.
2. **Stale UI Automation element IDs:** Clicking `#12` after a window changed or navigated must refuse with a fresh re-read instead of clicking the wrong button (e.g., wrong tab or destructive button).
3. **Password field & delete protection:** `desktop_type` and `desktop_point` (screenshot Set-of-Marks) must never type into `IsPassword=True` controls or upload a screenshot while a password field is visible; `match_fast_command` must never match delete/remove/erase/uninstall/format commands.
4. **Screen Share toggle enforcement:** `desktop_elements`, local OCR, and Set-of-Marks screenshot capture must respect `kill_switch_engaged` (`423`) and `share_state["enabled"]` (`403` for any cloud image upload).
5. **Echo & double-response race:** When a spoken command runs via the local fast path while returning to standby, the wake listener must not immediately re-trigger on Sunflower's own `"Done."` chime or TTS confirmation, and `uvicorn`/COM threads must share MTA (`COINIT_MULTITHREADED`) cleanly without crashing UIA.

---

### Task 1: Spoken Zero-LLM Fast Path + Eager `"open X and ..."` Execution

**Why (from OpenUltron):** `ultron_brain.py:1643-1960` (`_INSTANT`) runs time, date, volume, media, scroll, tab, brightness, lock, and known app commands in ~0.1 s with zero AI call. `pilot_mode.py:488` (`_OPEN_FIRST`) launches `"open Calculator and add 12 and 30"` immediately *before* calling any model. Sunflower currently only runs `fast_commands.py` from the **typed** command bar, not voice.

**Files:**
- Modify: `services/voice_brain/src/sunflower_voice_brain/fast_commands.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/wake_listener.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/server.py`
- Modify: `services/control_api/src/sunflower_control_api/ui/index.html`
- Test: `tests/test_fast_commands.py`, `tests/test_wake_listener.py`

**Interfaces:**
- Produces: `parse_wake_and_command(text: str, wake_name: str) -> tuple[bool, str]` in `wake_listener.py`
- Produces: `match_fast_command(raw_text: str) -> tuple[str, dict[str, Any]] | None` (expanded with `time`, `date`, `lock`, `scroll`, `back`/`forward`, `brightness`, `focus`, and `split_eager_open(raw_text: str) -> tuple[tuple[str, dict[str, Any]] | None, str]`)
- Produces: `wake.command` WebSocket event payload `{"type": "wake.command", "wake_id": int, "phrase": str, "command": str, "matched": bool, "tool_name": str | None, "reply": str | None}`

- [ ] **Step 1: Write failing tests** for `match_fast_command` (time/date, lock PC, scroll up/down, back/forward, brightness, reject `"delete temp files"`), `split_eager_open("open Brave and search AI news")`, and `parse_wake_and_command("hey friday open youtube", "Friday") == (True, "open youtube")` plus non-wake `"open youtube" == (False, "")`.
- [ ] **Step 2: Run tests to verify failure** — Run: `pytest tests/test_fast_commands.py tests/test_wake_listener.py -v` (expected: FAIL on missing functions/aliases).
- [ ] **Step 3: Implement expanded `fast_commands.py`** — Add instant aliases (`time`, `date`, `back`, `forward`, `scroll up/down`, `lock pc`, `brightness`), `split_eager_open()`, and short spoken confirmation strings (`"Done."`, `"Opening YouTube."`, etc.) while keeping the delete regex guard intact.
- [ ] **Step 4: Implement two-stage local wake command capture in `wake_listener.py`** — When `"hey {wake_name}"` triggers, keep reading the local microphone for up to `1.4 s` (or `0.35 s` silence) with an unrestricted short Vosk utterance pass only if no inline command followed `"hey {name}"`. If `match_fast_command(cmd)` succeeds, dispatch locally via callback in `<50 ms`, emit `wake.command` with `matched=True`, mute recognition for `0.6 s` (no echo trigger), and stay in offline standby. Otherwise emit `wake.detected` with `initial_command` (or eager-open result) to hand straight to LiveKit. Zero audio leaves the PC before wake.
- [ ] **Step 5: Wire short local confirmation audio in `ui/index.html`** — Use cached `AudioContext` chime + instant `speechSynthesis` (or LRU-cached short WAVs served from `/agent/fast-command`, mirroring OpenUltron `ultron_voice.py:100` `lru_cache(maxsize=64)` for `<= 60` chars) and display the instant result in the HUD feed.
- [ ] **Step 6: Verify & commit** — Run `pytest tests/test_fast_commands.py tests/test_wake_listener.py -v` and `node --check`. Commit: `perf(voice): route spoken instant commands locally before LiveKit/LLM`.

---

### Task 2: Cut Wake-to-LiveKit Connect Latency (Two-Tier Warm Link)

**Why (from OpenUltron):** OpenUltron feels instant because its listener never connects to a WebRTC room after wake — it posts directly to `127.0.0.1:8000`. Sunflower currently runs `lkRoom.connect()` + agent dispatch + Gemini Live handshake *after* `"Hey {name}"`.

**Files:**
- Modify: `services/control_api/src/sunflower_control_api/ui/index.html`
- Modify: `services/voice_brain/src/sunflower_voice_brain/agent.py`
- Test: `tests/test_voice_brain_phase2.py`

**Interfaces:**
- Produces: Optional `keepWarm` setting in UI (`localStorage`), defaulting to **Option A (zero idle cloud cost)**; **Option B (Study Warm Link)** pre-connects LiveKit with `setMicrophoneEnabled(false)` (zero mic bytes published until wake) and auto-sleeps after 5 quiet minutes.
- Produces: `preconnect` link hint to `LIVEKIT_URL` origin on page load.

- [ ] **Step 1: Write failing test** verifying `agent.py` skips duplicate `"Yes?"` `generate_reply()` when an `initial_command` data message arrives immediately at session start (saves ~475 ms + avoids talking over the user's command!).
- [ ] **Step 2: Run test to verify failure** — Run: `pytest tests/test_voice_brain_phase2.py -v`.
- [ ] **Step 3: Implement `<link rel="preconnect">` + fast handoff + optional warm muted session** in `ui/index.html` and `agent.py` (data-channel `sunflower.wake_ping` when warm; unpublished mic track before wake; 5-minute idle teardown).
- [ ] **Step 4: Measure wake-to-first-audio** against baseline (record `wake_detected_at` → `first_audio_at` ms in Subsystem Console).
- [ ] **Step 5: Verify & commit** — Run `pytest tests/test_voice_brain_phase2.py -v` and `node --check`. Commit: `perf(livekit): preconnect and support zero-audio muted warm link`.

---

### Task 3: Fast Win32 Window Cache + Single-Call UI Automation Tree (Replacing Screenshot-First Clicking)

**Why (from OpenUltron):** `desktop_control.py:701-780` caches Win32 `EnumWindows` (`_HWNDS`) and reads visible on-screen controls via **one** cached UIA COM `BuildUpdatedCache` call (`3.3 s → 0.1 s` measured in their repo, 15 s TTL), plus reuses already-open apps (`app_window` → `focus`) and browser tabs (`TabItem` match). Sunflower's `ui_automation.py` currently only runs slow `pywinauto` `list_windows()`.

**Files:**
- Modify: `services/windows_agent/src/sunflower_windows_agent/ui_automation.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/tools.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/dispatcher.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/server.py`
- Modify: `services/voice_brain/src/sunflower_voice_brain/live_tools.py`
- Modify: `services/voice_brain/src/sunflower_voice_brain/agent.py`
- Modify: `services/voice_brain/src/sunflower_voice_brain/persona.py`
- Modify: `packages/protocol/src/sunflower_protocol/safety.py` (register new `windows.desktop_*` tools as `RiskTier.SAFE` — delete guard unchanged)
- Test: `tests/test_ui_automation_fast.py`

**Interfaces:**
- Produces on `WindowsUIAutomation`:
  - `list_windows(limit: int = 40) -> list[dict[str, Any]]` (Win32 `EnumWindows` + `_HWNDS` cache)
  - `snapshot_elements(app: str = "", fresh: bool = False, limit: int = 120, include_unnamed: bool = False) -> dict[str, Any]` (`window`, `hwnd`, `elements`: `[#id Type Name]`, `texts`, `has_password`)
  - `click_element(id: int | None = None, name: str = "", app: str = "", double: bool = False, right: bool = False) -> dict[str, Any]` (re-validates `#id` name/type/pos within 12 px before clicking!)
  - `type_in_element(text: str, id: int | None = None, field: str = "", app: str = "") -> dict[str, Any]` (blocks `IsPassword=True`)
  - `switch_to_tab(site: str) -> bool`

- [ ] **Step 1: Write failing tests** (with fake COM/element snapshot objects) verifying: 15 s cache reuse, `#id` stale-move refusal (>12 px drift), password field block on `type_in_element`, `switch_to_tab` match, and `classify_tool` returns `RiskTier.SAFE` for `windows.desktop_elements` / `windows.desktop_click` / `windows.desktop_type` while keeping `windows.delete_file` `DESTRUCTIVE`.
- [ ] **Step 2: Run test to verify failure** — Run: `pytest tests/test_ui_automation_fast.py -v`.
- [ ] **Step 3: Implement fast Win32 `EnumWindows` + `COINIT_MULTITHREADED` + single-call UIA `CreateCacheRequest`/`BuildUpdatedCache`** in `ui_automation.py`. Check if `uiautomation` needs installing on `D:\idea format\.venv` (lightweight pure-Python COM wrapper, no C toolchain needed); if not desired, bind directly via `comtypes` (already checkable in venv).
- [ ] **Step 4: Wire `open_app` / `open_url` reuse** — Focus an already-open app window instead of launching duplicates, and check `TabItem` titles before opening a duplicate site tab (unless user says "new" / "another").
- [ ] **Step 5: Expose `desktop_elements`, `desktop_click`, `desktop_type` tools** to `agent.py` and update `persona.py` so Sunflower checks `desktop_elements` (~0.1 s) *before* calling `read_screen` (~2.5–3.4 s).
- [ ] **Step 6: Verify & commit** — Run `pytest -v` (all prior + new tests pass). Measure real `desktop_elements` timing on Brave/Notepad. Commit: `perf(windows): add cached single-call UIA tree, element click, and window/tab reuse`.

---

### Task 4: Hybrid Screen Vision — Local Windows OCR + Set-of-Marks Tag Clicking

**Why (from OpenUltron):** `screen_text.py` + `desktop_control.py:837-875` (`_locate`) solve the two cases UIA misses without guessing `(x, y)` floats:
1. Text visible in canvas/PDF/Electron apps → read locally via Windows' built-in OCR (`ocr.ps1`), zero cloud upload.
2. Unnamed icons → draw small numbered red tags on clickable UIA boxes and ask the vision model **only for the tag number** (`9/12` accuracy vs `1–3/12` for raw coordinates in OpenUltron's tests, and ~10× fewer output tokens).

**Files:**
- Create: `services/windows_agent/src/sunflower_windows_agent/ocr.ps1`
- Create: `services/windows_agent/src/sunflower_windows_agent/screen_text.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/remote_desktop.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/server.py`
- Modify: `services/voice_brain/src/sunflower_voice_brain/live_tools.py`
- Test: `tests/test_screen_text.py`

**Interfaces:**
- Produces: `find_text_on_screen(img: Image, target: str, scale: int = 2) -> list[tuple[int, int, str]]`
- Produces: `draw_set_of_marks(img: Image, marks: list[dict[str, Any]], box: tuple[int, int, int, int]) -> bytes`
- Produces: `POST /agent/screen/point` accepting `{"target": str, "monitor_index": int}` → OCR first (local), then Set-of-Marks `gemini-3.5-flash-lite` tag-number lookup (blocked if `has_password` or `asks_for_secret` or `!share_state["enabled"]`).

- [ ] **Step 1: Write failing tests** for `find_text_on_screen` parsing OCR JSON lines (single-word and multi-word boxes), `asks_for_secret` detection (English + Hindi `पासवर्ड`), `draw_set_of_marks` tag placement, and `403` refusal when `share_state["enabled"]` is False or password field is present.
- [ ] **Step 2: Run test to verify failure** — Run: `pytest tests/test_screen_text.py -v`.
- [ ] **Step 3: Implement `ocr.ps1`, `screen_text.py`, `draw_set_of_marks`, and `/agent/screen/point`** — Notice `ocr.ps1` uses built-in Windows 10/11 `Windows.Media.Ocr.OcrEngine` (zero downloads!). Clamp Set-of-Marks JPEG to `1280px` Q75 so upload stays tiny while red tags stay legible.
- [ ] **Step 4: Wire `point_screen(target)`** in `live_tools.py` / `agent.py` as fallback when `desktop_click` can't find a named control.
- [ ] **Step 5: Verify & commit** — Run `pytest -v`. Commit: `perf(vision): add local Windows OCR and Set-of-Marks tag pointing`.

---

### Task 5: Pre-Warming, Fail-Fast Circuit Breaker, Telemetry & One-Click Launcher

**Why (from OpenUltron):** `ultron_voice.py:80` warms heavy imports on a background thread (they measured `scipy.signal` blocking first reply ~40 s!), `vision_mode.py:72` adds a `120 s` cooldown (`_DOWN`) so a flaky endpoint fails fast instead of stalling every turn, and `Start Ultron.cmd` launches cleanly without opening extra terminals.

**Files:**
- Modify: `services/windows_agent/src/sunflower_windows_agent/server.py`
- Modify: `services/windows_agent/src/sunflower_windows_agent/remote_desktop.py`
- Create: `Start Sunflower.cmd`
- Modify: `services/control_api/src/sunflower_control_api/ui/index.html`
- Test: `tests/test_vision_circuit_breaker.py`

**Interfaces:**
- Produces: `_warmup_background()` thread in `server.py` pre-importing `vosk`, `mss`, `PIL`, `uiautomation`/`comtypes`, and `google.genai`.
- Produces: `_MODEL_COOLDOWN` (`120 s`) in `remote_desktop.py` + `last_timings` dict in `/agent/status` (`wake_ms`, `fast_match_ms`, `uia_ms`, `ocr_ms`, `vision_ms`).

- [ ] **Step 1: Write failing test** for `_MODEL_COOLDOWN` skipping a failed vision call cleanly inside the 120 s window and reporting `last_timings` from `/agent/status`.
- [ ] **Step 2: Run test to verify failure** — Run: `pytest tests/test_vision_circuit_breaker.py -v`.
- [ ] **Step 3: Implement background import warm-up, circuit breaker, timing metrics display in Subsystem Console drawer, and `Start Sunflower.cmd`** (starts `run_local.py` + `sunflower_voice_brain.agent dev` cleanly and opens `http://127.0.0.1:8000/ui`).
- [ ] **Step 4: Run full suite & smoke check** — Run `pytest -v`, `node --check`, and benchmark each metric (`fast_command`, `desktop_elements`, `ocr`, `point_screen`, `wake_to_action`). Commit: `perf(runtime): add background warm-up, model cooldown, timing telemetry, and launcher`.

---

## Explicitly NOT Adopting from OpenUltron (and Why)

| OpenUltron Feature | Why We Skip It on Sunflower |
| :--- | :--- |
| Local Ollama `qwen3.5:2b` (~2.7 GB RAM/VRAM) | Too heavy/slow for this laptop's Intel Iris Xe + ~2.8 GB free RAM; `gemini-live-1` (1.04 s) and `gemini-3.5-flash-lite` (2.1–3.4 s) are far faster. |
| `faster-whisper tiny.en` burst wake check (~0.3 s CPU) | Our restricted-grammar Vosk listener (`100 ms` chunks, `hey {name}` + `[unk]`) is already lighter and faster. |
| Replacing LiveKit + `gemini-live-1` with STT → LLM → Edge TTS | Worse for 1–2 hour conversational study sessions (loses native barge-in, Hindi/English prosody, `contextWindowCompression`, and cellular WebRTC relay). |
| Confirm-on-every-risky-action prompts | Conflicts with user's Kill-Switch-only policy (only file deletion stays approval-gated, plus password-field blocks). |
| Rust workspace (`rust/crates/*`) | No MSVC Build Tools (`cl.exe`) installed; none of the latency bottlenecks above are Python CPU loops. |
