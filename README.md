# Sunflower

**A low-latency, cross-platform voice AI companion and internet-based remote PC assistant** built on **LiveKit WebRTC**, **Gemini Live**, offline **Vosk** wake detection, zero-LLM local command execution, and cached native **Windows UI Automation**.

Sunflower unifies free-flowing conversational AI (English and Hindi, engineered for 1–2 hour continuous study sessions with rolling continuity) and direct OS automation inside a single interface — staying completely offline on standby, routing routine commands locally in milliseconds, and falling back to cloud speech/vision only when required.

---

## Platform Capabilities

| Direction | Capability | Mechanism |
| :--- | :--- | :--- |
| **Phone → Windows PC** | Full remote control over the internet | LiveKit WebRTC data/video + Win32 `SendInput` / `ctypes` / UIA (no cable, Bluetooth, or same-LAN required) |
| **Windows PC ↔ Android** | Bidirectional screen & control | Flutter client + Kotlin `MediaProjection` & `AccessibilityService` bridges *(APK build pending Android SDK)* |
| **Windows PC → Stock iOS** | View-only + actions/sync | Swift `ReplayKit` broadcast extension (`view_only`) + `App Intents` / Siri Shortcuts *(OS restriction on non-jailbroken iOS)* |

---

## Architecture

Sunflower minimizes both **round-trip latency** and **unnecessary cloud token usage** by resolving commands at the cheapest layer that can handle them:

```mermaid
flowchart LR
    Mic["Windows Mic"] --> Wake["Offline Vosk Wake\n'Hey {name}' + [unk]\n(100ms chunks)"]
    Wake -->|"Matched locally"| LocalCmd["Zero-LLM Fast Path\n(fast_commands.py)\n< 50ms"]
    Wake -->|"Open-ended speech\nor bare wake"| LiveKit["LiveKit WebRTC\n(Pre-warmed Worker)"]
    LiveKit --> Gemini["Gemini Live\ngemini-3.1-flash-live-preview\n(Auto-failover cooldown)"]
    LocalCmd --> Agent["Windows Agent\n127.0.0.1:8001"]
    Gemini -->|"Tool calls"| Agent
    Agent --> UIA["1. Win32 + Single-Call\nCOM UIA Tree (15s cache)"]
    UIA -->|"Canvas / unlabeled"| OCR["2. Built-in Windows OCR\n(ocr.ps1, offline)"]
    OCR -->|"Icon only\n(Share Screen ON)"| SoM["3. Set-of-Marks Vision\ngemini-3.5-flash-lite"]
    Agent --- Safety["SafetyGate\nKill Switch · Delete Approval\nPassword-Field Block"]
    HUD["Neural HUD\n127.0.0.1:8000/ui"] <-->|"REST + WS"| API["Control API\n127.0.0.1:8000"]
    HUD <-->|"REST + WS"| Agent
    API --- DB[("SQLite / PostgreSQL\nSessions · Notes · SM-2")]
```

### Key Engineering Choices

- **Two-stage local wake & zero-LLM fast path:** Standby runs an offline restricted-grammar Vosk recognizer (`["hey {name}", "[unk]"]`). Zero microphone audio leaves the machine before the wake phrase. Immediately after wake, a short on-device pass (`0.22 s` bare-wake silence window, `0.30 s` trailing-speech cutoff) checks `match_fast_command()` and `split_eager_open()`. Everyday actions (*open YouTube, volume up, next tab, go back, lock PC, time, date*) execute locally without touching LiveKit or an LLM, while compound commands (*"open Brave and search..."*) launch the first step eagerly before handing the remainder to Gemini.
- **Native speech-to-speech with quota failover:** Active conversations run over LiveKit WebRTC directly against `gemini-3.1-flash-live-preview` with `AutomaticActivityDetection` (`START/END_SENSITIVITY_HIGH`, `prefix_padding_ms=100`, `silence_duration_ms=250`), `contextWindowCompression`, and `sessionResumption` for long sessions. A `180 s` cooldown failover (`pick_live_model`) switches automatically between `gemini-3.1-flash-live-preview` → `gemini-4-live` → `gemini-live-1` on `1011`/`429` quota errors; `thinking_level=LOW` is applied only on models verified to keep tool calling enabled with it (`gemini-4-live` omits it).
- **Single-call cached Windows UI Automation:** Replaces slow `pywinauto` tree walks with Win32 `EnumWindows` + HWND caching and a single `comtypes` COM `IUIAutomation.CreateCacheRequest()` / `BuildUpdatedCache()` call (`COINIT_MULTITHREADED` for FastAPI worker thread safety). Results are cached for `15 s` per window, element `#id` clicks verify `<= 12 px` drift before acting, `open_allowed_app` focuses already-open windows, and `open_url` switches to matching open browser tabs for bare sites.
- **Hybrid screen perception (privacy-first fallback):** Clicking or reading falls through (1) UIA element tree, (2) offline Windows `Windows.Media.Ocr` (`ocr.ps1`), and (3) Set-of-Marks numbered red tag lookup via `gemini-3.5-flash-lite` (protected by a `120 s` circuit breaker on upstream failure).
- **Pre-warmed runtime & zero-click HUD:** The LiveKit worker keeps 1 idle job process warm and pre-imports `RealtimeModel` / toolkit dependencies to prevent first-wake event-loop stalls. The Windows agent pre-imports `mss`, `PIL`, `comtypes`, `vosk`, `sounddevice`, and `google.genai` in a background thread and reports live `timings_ms` telemetry (`wake_ms`, `fast_match_ms`, `uia_ms`, `ocr_ms`, `vision_ms`) in the HUD's collapsible **Subsystem Console**.

---

## Measured Local Benchmarks

*Measured on the development laptop (Intel Core i5-1240P, 15.7 GB RAM, Intel Iris Xe integrated GPU, no NVIDIA/CUDA):*

| Operation | Measured Latency | Notes |
| :--- | :--- | :--- |
| `list_windows()` (Win32 `EnumWindows`) | **7.9 ms** | 6 visible windows |
| `snapshot_elements()` (cold, incl. COM load) | **186.9 ms** | Single `BuildUpdatedCache` call |
| `snapshot_elements()` (15 s cache hit) | **0.09 ms** | Per-HWND in-memory cache |
| `capture_jpeg()` (`960px`, Q60, `BILINEAR`) | **42.5 ms** (~29 KB) | Down from 168.0 ms (~60 KB) |
| `POST /agent/fast-command` (cold HTTP) | **86.9 ms** | Zero LLM / cloud involvement |
| `gemini-3.1-flash-live-preview` connect | **307 ms** | Selected default (`thinking_level=LOW`, tool calling verified) |
| `gemini-4-live` connect | **1,279 ms** | Automatic fallback (`thinking` disabled for tool calls) |
| `gemini-3.5-flash-lite` screen vision | **2.1–3.4 s** | Synthetic vs real 1920×1080 desktop |
| LiveKit worker job-runner pre-warm | **1.9–2.9 s** | Paid once at startup, `0.0 s` on subsequent dispatches |

---

## Security & Privacy Model

| Control | Behavior |
| :--- | :--- |
| **Wake-word privacy** | Offline Vosk strictly requires `"hey {room name}"`; rejects bare name, `"hi"`, `"ok"`, and `[unk]`. Zero audio leaves the PC during standby. |
| **Kill Switch** | `POST /agent/kill` (and HUD button / tray) immediately halts execution, fast commands, screen streaming, OCR, vision, and remote input (`423 Locked`). |
| **File deletion guard** | `windows.delete_file` is always `RiskTier.DESTRUCTIVE` (requires explicit single-use HMAC-SHA256 approval token bound to `device_id`, `tool_name`, `args_hash`, `nonce`, and `exp`). `windows.run_shell` blocks delete commands via `_DELETE_COMMAND_PATTERN`. Unknown tools fail closed as `DESTRUCTIVE`. |
| **Credential & screen protection** | `desktop_type` refuses `IsPassword=True` and sensitive field names (`password`, `pin`, `otp`, `cvv`, `card number`). `POST /agent/screen/point` and `/agent/screen/analyze` refuse cloud uploads when **Share Screen** is OFF (`403`) or when password fields / secret labels (English or Hindi `पासवर्ड`) are detected. |
| **Auth & pairing** | Devices pair via Ed25519 challenge/response (`POST /pair/challenge` → `POST /pair/confirm`) and receive HS256 JWTs checked against live DB revocation state. Zero-click `POST /pair/auto-local` is restricted to loopback and rejects `X-Forwarded-For` / `Forwarded` (`403`). |
| **URL & filesystem sandbox** | `windows.open_url` allows only `http`/`https` schemes. File listing/reading/deletion enforce `resolve_safe_path()` within `SUNFLOWER_STUDY_ROOTS`. |

> **Operational note:** Never commit `.env` (git-ignored). For everyday PC control, the configured policy runs known non-deleting tools directly (`RiskTier.SAFE`) with the emergency Kill Switch and file-delete approval gate active.

---

## Repository Layout

```text
.
├── packages/protocol/          # Typed schemas, canonical call hashing, SafetyGate, ApprovalService, KillSwitch
├── services/control_api/       # FastAPI hub (:8000), Ed25519/JWT auth, LiveKit token minting, Study DB, WS events, Neural HUD
├── services/windows_agent/     # FastAPI RPC (:8001), dispatcher, sandbox, Win32/COM UIA, OCR (ocr.ps1), Vosk wake, tray
├── services/voice_brain/       # LiveKit Agents worker, Gemini Live failover, persona, fast_commands, PDF ingestion, SM-2
├── apps/client_flutter/        # Cross-platform Flutter client + Kotlin (Android) & Swift (iOS) native bridges
├── infra/                      # Dockerfile.backend, docker-compose.yml, Caddyfile, livekit.yaml
├── .github/workflows/          # macOS CI workflow (ios-build.yml)
├── scripts/run_local.py        # Starts Control API (:8000) + Windows Agent (:8001) together with background warm-up
├── Start Sunflower.cmd         # One-click Windows launcher (Hub + Agent + Voice worker + browser HUD)
├── plans/                      # Architecture master plan, Mermaid flowcharts, study design, and speed plan
└── tests/                      # 84 automated tests covering protocol, safety, API, UIA, OCR/SoM, wake, and failover
```

---

## Quick Start (Windows)

### Prerequisites

- **Python 3.12+** (workspace venv at `.venv`)
- **LiveKit Cloud** credentials (`LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`) and a **Gemini API key** (`GEMINI_API_KEY`) for live voice & vision
- **Offline Vosk model** (`vosk-model-small-en-us-0.15`) placed at `D:\sunflower-tools\models\vosk-model-small-en-us-0.15` for local wake-word standby

### 1. Configure Environment

```powershell
Copy-Item .env.example .env
# Edit .env with your secrets and allowed study directories
```

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `DATABASE_URL` | `sqlite:///./sunflower_data/sunflower.db` | Local SQLite DB (`postgresql://...` in production) |
| `SUNFLOWER_JWT_SECRET` | *(required in prod)* | HS256 signing key for device session JWTs |
| `SUNFLOWER_PAIRING_CODE` | *(required in prod)* | One-time code for remote Ed25519 device pairing |
| `SUNFLOWER_APPROVAL_SECRET` | *(falls back to JWT secret)* | HMAC-SHA256 signing key for delete approvals |
| `SUNFLOWER_APPROVAL_TTL_SECONDS` | `120` | Expiry window for single-use approval tokens |
| `SUNFLOWER_STUDY_ROOTS` | `D:\study` | Comma-separated sandboxed folders for file tools |
| `SUNFLOWER_REMOTE_CONTROL` | `false` | Set `true` to enable `POST /agent/remote/input` |
| `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | *(empty)* | LiveKit Cloud or self-hosted WebRTC relay |
| `GEMINI_API_KEY` | *(empty)* | Gemini Live voice + fast vision fallback |
| `GEMINI_LIVE_MODEL` | `gemini-3.1-flash-live-preview` | Primary Live model (auto-fails over on quota error) |
| `GEMINI_VISION_MODEL` | `gemini-3.5-flash-lite` | Fast screenshot analysis & Set-of-Marks tag picker |

### 2. Run

**One-click launcher:** double-click [`Start Sunflower.cmd`](./Start%20Sunflower.cmd) to start the Control Hub, Windows Agent, and pre-warmed LiveKit voice worker and open `http://127.0.0.1:8000/ui`.

**Manual launch (two terminals):**

```powershell
# Terminal 1: Control API (127.0.0.1:8000) + Windows Agent (127.0.0.1:8001)
& "D:\idea format\.venv\Scripts\python.exe" scripts\run_local.py

# Terminal 2: Pre-warmed LiveKit + Gemini Live Voice Worker
& "D:\idea format\.venv\Scripts\python.exe" -m sunflower_voice_brain.agent dev
```

Open **`http://127.0.0.1:8000/ui`**, pick your wake identity (e.g., `sunflower` or `friday`) and microphone, and say `"Hey {name}"` (or `"Hey {name}, open YouTube"`). Say `"go to sleep"` or `"bye {name}"` to return to offline standby.

---

## API Surface

### Control API (`http://127.0.0.1:8000`)

| Group | Endpoints |
| :--- | :--- |
| **Core & HUD** | `GET /health`, `GET /ui`, `GET /ui/vendor/livekit-client.umd.min.js`, `WS /ws/events` |
| **Auth & Devices** | `POST /pair/challenge`, `POST /pair/confirm`, `POST /pair/auto-local` *(loopback only)*, `GET /devices`, `DELETE /devices/{device_id}`, `POST /livekit/token`, `GET /audit` |
| **Study & Continuity** | `POST/GET /study/sessions`, `POST /study/sessions/{id}/turns`, `POST /study/sessions/{id}/checkpoint`, `GET /study/sessions/{id}/resume`, `POST /study/sessions/{id}/complete`, `GET /study/sessions/{id}/export`, `POST/GET /study/concepts`, `POST /study/flashcards`, `GET /study/flashcards/due`, `POST /study/flashcards/{id}/review`, `POST /study/materials/ingest`, `GET /study/materials/search` |

### Windows Agent (`http://127.0.0.1:8001`)

| Group | Endpoints |
| :--- | :--- |
| **Status & Safety** | `GET /agent/status` *(includes `timings_ms`)*, `POST /agent/execute`, `GET /agent/approvals`, `POST /agent/approvals/{id}/approve`, `POST /agent/approvals/{id}/deny`, `POST /agent/kill`, `POST /agent/reset` |
| **Fast Path & Wake** | `POST /agent/fast-command`, `GET /agent/wake/devices`, `GET /agent/wake/status`, `POST /agent/wake/start`, `POST /agent/wake/stop`, `WS /agent/wake/ws` |
| **Screen, Vision & Input** | `GET /agent/screen/monitors`, `GET/POST /agent/screen/share`, `GET /agent/screen/frame`, `WS /agent/screen/ws`, `POST /agent/screen/analyze`, `POST /agent/screen/point`, `POST /agent/remote/input`, `GET /agent/windows` |

---

## Testing & Verification

```powershell
# Full Python test suite (offline, no API keys required)
& "D:\idea format\.venv\Scripts\python.exe" -m pytest -v

# Flutter client tests & analysis
$env:PUB_CACHE='D:\sunflower-tools\pub-cache'
& "D:\sunflower-tools\flutter\bin\flutter.bat" --no-version-check test apps/client_flutter
```

Latest verified test results:
- **Python (`pytest -v`):** `83 passed, 1 skipped` (Windows symlink test skipped without elevation).
- **Neural HUD JS (`node --check`):** exit `0`.
- **Flutter (`flutter test`):** `2/2 passed` (`flutter analyze`: 0 errors, 0 warnings).

---

## Project Status & Roadmap

| Component | Status |
| :--- | :--- |
| Protocol, SafetyGate, Ed25519/JWT Control API, Study DB & PDF RAG | Complete & tested |
| Offline Vosk wake (`Hey {name}`), instant local fast path, Neural HUD | Complete & running locally |
| LiveKit + Gemini Live voice with `307 ms` connect & quota failover | Complete & verified |
| Cached Win32/COM UIA tree, window/tab reuse, offline OCR + Set-of-Marks | Complete & tested |
| Flutter cross-platform client (`apps/client_flutter`) | Tested via `flutter test`; native APK/EXE build requires Android SDK / MSVC C++ Build Tools |
| iOS companion (`ReplayKit` + `App Intents`) | Swift bridges & `.github/workflows/ios-build.yml` scaffolded; requires macOS / Xcode CI signing |
| 24/7 Self-hosting (`infra/docker-compose.yml`) | Docker Compose, Caddy, and LiveKit config scaffolded; ready for VPS deployment |

---

## Documentation

Canonical design specs, flowcharts, and implementation plans live in [`plans/`](./plans/README.md):

1. [`01-sunflower-master-plan.md`](./plans/01-sunflower-master-plan.md) — System architecture, OS constraints, and stack decisions
2. [`02-sunflower-flowcharts.md`](./plans/02-sunflower-flowcharts.md) — Voice, study, reconnect, remote desktop, and safety diagrams
3. [`03-sunflower-study-mode-design.md`](./plans/03-sunflower-study-mode-design.md) — Continuous conversational teaching & memory design
4. [`04-phase-0-2-backend-implementation-plan.md`](./plans/04-phase-0-2-backend-implementation-plan.md) — Core backend TDD plan
5. [`05-sunflower-remaining-phases.md`](./plans/05-sunflower-remaining-phases.md) — Multi-platform roadmap & SDK gates
6. [`06-sunflower-speed-plan-from-openultron.md`](./plans/06-sunflower-speed-plan-from-openultron.md) — Latency optimizations adopted after studying OpenUltron
