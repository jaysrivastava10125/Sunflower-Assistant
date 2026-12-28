# Sunflower — Remaining Phases Roadmap (After Core Backend `5e246eb`)

This is the single main roadmap for everything remaining after the core backend foundation (`packages/protocol`, `services/control_api`, `services/windows_agent`, `services/voice_brain` — 35/35 offline tests passing).

> **Download Rule:** Standing permission granted to install needed packages strictly onto **`D:\` drive**.
> **Unified Mode Update:** All separate modes/personas were removed into **one unified Sunflower voice experience** that talks freely, supports 1–2 hour learning sessions, and immediately executes everyday PC voice commands (`open_url`, `search_web`, `open_app`, `press_hotkey`, `type_text`, `list_windows`, `clipboard`, `read_study_file`). Destructive actions (`delete_file`, `run_shell`) remain approval-gated alongside the emergency Kill Switch.

---

## Phase Overview

| Phase | Name | Download Gate | Status |
| :--- | :--- | :--- | :--- |
| **Phase 1** | **Live Runtime Wiring & Sunflower Local Console** | **None (0 downloads)** — uses packages already on `D:\` | **Done (`631e459`)** |
| **Phase 2** | **Live Human-Like Voice & PDF Study Mode** | Gate #1 (`D:\`): `livekit-agents`, `livekit-plugins-google`, `google-genai`, `pymupdf` — installed | **Code done — awaiting LiveKit Cloud & Gemini API keys** |
| **Phase 3** | **Windows Remote Desktop & Full PC Automation** | Gate #2 (`D:\`): `mss`, `pillow`, `pywinauto`, `pystray` — installed | **Done** (optional `playwright` deferred) |
| **Phase 4** | **Cross-Platform App (Windows + Android) & Bidirectional Control** | Gate #3 (`D:\`): **Flutter 3.50.4 / Dart 3.14.4 installed** (`flutter test` passing); Android SDK / VS C++ pending for native APK / EXE compilation | **App verified with `flutter test`; native APK/EXE build pending SDKs** |
| **Phase 5** | **iOS Companion & 24/7 Cloud Deployment** | Mac/Xcode or GitHub Actions (`ios-build.yml`) + VPS/Docker + `coturn` | **Infra & Swift bridges scaffolded — awaiting Mac/CI + VPS** |

---

## Phase 1 — Live Runtime Wiring & Sunflower Local Console (Now, Zero Downloads)
- **Windows Agent Live RPC Server (`services/windows_agent/server.py`):**
  - FastAPI service wrapping `WindowsDispatcher`, `ApprovalService`, and `KillSwitch`.
  - Queues `sensitive`/`destructive` actions as `pending_approval` instead of silently failing, exposing `approve`, `deny`, `kill`, and `reset` endpoints.
- **Control API Study & Event Upgrades (`services/control_api`):**
  - `POST /study/concepts`, `POST /study/flashcards`, `GET /study/sessions/{id}/export` (Markdown notes export via `StudyEngine`).
  - Live WebSocket event stream (`WS /ws/events`) broadcasting device pairing, study turns, and approval updates.
- **Built-in Sunflower Web Console (`GET /ui`):**
  - Plain HTML/CSS/JS console served directly from FastAPI (zero npm/Flutter downloads).
  - Living animated Sunflower orb, paired device manager, Study Mode board (kickoff, persona switch, turn log, SM-2 flashcard review, Markdown export), PC Tasks & Approval queue, Kill Switch button, and phase readiness indicators.
- **Exit Check:** All automated Phase 1 + prior tests pass, and `http://127.0.0.1:8000/ui` runs locally on Windows.

## Phase 2 — Live Human-Like Voice & PDF Study Mode (Download Gate #1)
- Install `livekit-agents`, `google-genai`, and `pymupdf` onto `D:\idea format\.venv` (cache on `D:\sunflower-tools\uv-cache`).
- Add LiveKit Cloud + Gemini API keys to `.env`.
- Wire real bidirectional audio streaming in `services/voice_brain/agent.py` with barge-in interruption, `contextWindowCompression`, `GoAway` + `sessionResumption` reconnect, rolling 5-minute Postgres/SQLite summaries, live PDF reading, and async tool calling into `windows_agent`.
- **Exit Check:** Hold a real natural spoken Study Mode session (including a simulated/real socket reset) with zero lost context and live note export.

## Phase 3 — Windows Remote Desktop & Full PC Automation (Download Gate #2)
- Add DXGI/screen capture video streaming over LiveKit WebRTC, mouse/keyboard injection (`SendInput`), `pywinauto` UI Automation, optional `playwright` browser control, and a Windows system-tray **Kill Switch** icon (`pystray`).
- **Exit Check:** Stream your Windows desktop and control mouse/keyboard smoothly through LiveKit relay.

## Phase 4 — Flutter App (Windows + Android) & Bidirectional Android Control (Download Gate #3)
- Install Flutter SDK + Android SDK (`adb`) strictly on `D:\`.
- Build one Flutter UI (voice orb, Study Board, remote viewer with coordinate scaling, approvals, QR pairing, kill switch).
- Add Kotlin native Android bridge: `MediaProjection` (Android 14+ foreground service flow), `AccessibilityService` (remote taps/swipes/typing/UI tree), and FCM wake-up alerts.
- **Exit Check:** Phone on 4G/5G cellular controls Windows PC (no local Wi-Fi/BT/cable), and Windows PC views/controls Android phone over the internet.

## Phase 5 — iOS Companion & 24/7 Cloud Deployment
- Compile/sign iOS app on Mac/Xcode or cloud macOS CI with `ReplayKit` Broadcast Upload Extension (`view_only`), `App Intents` / Siri Shortcuts, Action Button launcher, and APNs push notifications.
- Deploy backend via Docker Compose (`PostgreSQL + pgvector`, `Redis`, LiveKit or Cloud, `Caddy` TLS, `coturn` TURN over TCP 443) with production secrets and rate limits.
- **Exit Check:** iPhone runs Study Mode & controls Windows PC over cellular; Windows PC views shared iPhone screen & syncs notes/flashcards/Shortcuts 24/7.
