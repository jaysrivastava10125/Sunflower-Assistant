# Sunflower — Master Framework, Tools & Building Plan

**Sunflower** is **one unified, human-like cross-platform voice AI assistant** — no separate modes or persona switches. Talk freely like a friend/tutor for 1–2 hour conversations, ask/tell/learn like Jarvis in Iron Man, **and** tell Sunflower to control your devices directly by voice (open tabs, search the web, launch apps, press shortcuts, type text, check windows, read files, and remote-access devices over the internet).

> **Hard Scope Rules (Verified Before Design)**
> - **Connectivity:** Devices communicate **over the internet** (cellular data, home broadband, WebRTC STUN/TURN relay) — **no USB cable, no Bluetooth, no same-Wi-Fi requirement**. Each device still needs its own internet access.
> - **OS Control Reality:**
>   - **Phone → Windows PC:** Full remote screen view, mouse/keyboard control, file access, study screen sharing, and AI task automation.
>   - **Windows PC ↔ Android:** Full bidirectional remote screen view, touch/swipe/text injection, and AI task automation.
>   - **Windows PC → iPhone (iOS):** View-only screen broadcast (`ReplayKit`, manual tap to start) plus file/clipboard/flashcard sync and triggering **App Intents / Apple Shortcuts**. Third-party apps cannot inject OS-wide touches into other iOS apps over the internet.
> - **Unified Single Mode & Kill-Switch-Only Policy:** One seamless Sunflower conversation handles free chat (English/Hindi/multilingual), 1–2 hour learning sessions, **and** full direct Windows PC control (`open_url` with browser targeting, `search_web`, `open_allowed_app` incl. Brave/Chrome/Edge, `focus_window`, `press_hotkey`, `type_text`, `remote_input`, `run_shell` non-deleting commands, `list_windows`, `clipboard`, `read_text_file`). **Only file deletion** (`windows.delete_file` + delete-command guard in `run_shell`) stays blocked behind explicit approval, and the **Kill Switch** always halts everything instantly.

See also: [02-sunflower-flowcharts.md](./02-sunflower-flowcharts.md) and [03-sunflower-study-mode-design.md](./03-sunflower-study-mode-design.md).

---

## 1. Approaches Considered

| Approach | How It Works | Pros | Trade-offs |
| :--- | :--- | :--- | :--- |
| **A. Unified Custom Framework (Recommended)** | One **Flutter** app (Windows, Android, iOS) + **LiveKit** WebRTC + **Python `livekit-agents` Brain** + native OS plugins (Windows / Android / iOS) + **Study Mode Engine** | Single UI codebase, lowest-latency human voice + screen + data in one pipe, full control over Sunflower's personality, 1–2 hour study memory, and safety rules | Requires thin native bridges in Kotlin (Android), Swift (iOS), and Python/C++ (Windows); iOS builds need macOS/CI |
| **B. Glue Existing Open-Source Tools** | **Tailscale** + **RustDesk** + **Open Interpreter / Home Assistant** + separate voice app | Fastest weekend setup for basic remote access | Fragmented UX across 3–4 apps; no unified human-like 1–2 hour Study Mode synced with your live PC screen |
| **C. Fully Native Per Platform** | Separate **SwiftUI**, **Kotlin**, and **C# / WinUI 3** apps sharing the Python backend | Maximum native OS polish without Flutter wrappers | ~3× UI development and maintenance effort |

**Selected Call:** **Approach A (Unified Custom Framework)**, borrowing proven patterns from **UFO** (Windows UI automation), **Mobile-Agent** (multi-step Android GUI planning), **RustDesk** (relay/NAT traversal & E2EE discipline), and **LiveKit Agents** (real-time conversational voice).

---

## 2. Seven-Layer Framework Architecture

1. **Client Layer (Flutter + Thin Native Plugins):** Unified Sunflower UI — living voice orb/waveform, live transcript, Study Mode whiteboard/notes/quiz cards, device switcher, remote screen viewer, approval popups, and emergency stop button.
2. **Internet Transport & Relay Layer (LiveKit WebRTC + STUN/TURN):** One authenticated WebRTC room per active session carries **full-duplex voice audio**, **remote screen video**, and **low-latency data channels** (mouse/touch/clipboard/notes/tool RPCs) across 4G/5G and home broadband without port forwarding.
3. **Voice & Intelligence Brain (`livekit-agents` in Python):** Handles Voice Activity Detection (VAD), natural turn-taking, barge-in interruptions, prosody/persona prompting ("Sunflower" — warm, witty, calm human tutor), speech-to-speech reasoning, and async tool calling.
4. **Study Mode & Session Continuity Engine:** Powers **1–2 hour unbroken study sessions** using `contextWindowCompression`, `GoAway` handling + `sessionResumption` reconnects, rolling concept summaries, Socratic ask-tell-learn state tracking, live flashcard generation, and spaced repetition scheduling.
5. **Cross-Device Router & Safety Policy Gate:** Tracks online devices and OS capabilities in a **Device Capability Registry** and enforces **3 risk tiers** (Safe / Sensitive / Destructive) before any OS action executes.
6. **Platform Execution Agents (MCP Tool Servers):**
   - **Windows Agent:** PowerShell/CLI, file system, PDF/slide/code reading, `pywinauto` UI Automation, Win32 `SendInput` / `pyautogui`, `Playwright` browser control, screen capture, optional vision fallback.
   - **Android Agent (Kotlin):** `MediaProjection` (screen stream), `AccessibilityService` (tap/swipe/type/read UI tree), Android Intents, Notification Listener, foreground service lifecycle.
   - **iOS Bridge (Swift):** `ReplayKit` Broadcast Upload Extension (view-only share), `App Intents` / Siri Shortcuts triggers, Action Button launcher, APNs push notifications, clipboard/file/flashcard sync.
7. **Identity, Security & Long-Term Memory Layer:** Short-lived JWT room tokens, QR-code Ed25519 device pairing, encrypted credential storage, audit logs, and **PostgreSQL + `pgvector`** storing personal facts, study topics, mastery scores, weak spots, and session history.

---

## 3. Complete Tools & Tech Stack

### Core Runtime & AI Stack

| Layer | Tool / Library | Purpose | License / Cost Note |
| :--- | :--- | :--- | :--- |
| **Cross-Platform App UI** | **Flutter (Dart)** | Single UI codebase for Windows, Android, and iOS | Free / Open Source |
| **Realtime Transport** | **LiveKit (`livekit_client` + LiveKit Server)** | WebRTC audio, screen video, data channels, STUN/TURN relay over the internet | Open Source (self-host) or LiveKit Cloud free tier + usage |
| **Voice AI Orchestrator** | **LiveKit Agents (`livekit-agents`, Python)** | VAD, turn detection, barge-in interruption, session state, async tool calling | Free / Open Source |
| **Primary Speech-to-Speech Model** | **Gemini Live API** *(default pick)* | Natural human-like native audio (~200–300 ms latency), **`contextWindowCompression`** & **`sessionResumption`** for 1–2+ hour sessions, lower cost (~\$3/1M in, ~\$12/1M out audio tokens; roughly ~\$0.005/min in & ~\$0.018/min out) | Pay-per-use API |
| **Alternative Voice Model** | **OpenAI Realtime API** or **Modular (Deepgram STT + LLM + Cartesia/ElevenLabs TTS)** | Swap-in via LiveKit adapter if custom cloned voice or native WebRTC SIP is wanted (note: OpenAI Realtime single session caps at 60 min and costs ~\$32 in / ~\$64 out per 1M audio tokens) | Higher API cost |
| **Deep Study / Vision Reasoning** | Multimodal LLM API or local **Ollama** (on PC GPU) | Deep document/PDF/diagram explanations, quiz grading, screenshot vision fallback, offline PC-only mode | API usage or free local GPU |
| **Document / Study Ingestion** | **PyMuPDF / pdfplumber**, **python-pptx**, **Whisper** (optional lecture notes) | Lets Sunflower read textbooks, PDFs, slides, and code you want to study together | Free / Open Source |
| **Tool Protocol** | **Model Context Protocol (MCP)** | Standardized JSON tool contracts for Windows, Android, iOS, web, and study tools | Free / Open Source |
| **Control API & Memory** | **FastAPI (Python)** + **Redis** + **PostgreSQL (+ `pgvector`)** | Auth, JWT tokens, device presence, study progress, spaced repetition (SM-2/FSRS), audit logs, vector memory | Free / Open Source |

### Platform-Specific Remote Control & OS Automation Tools

| Platform | Capabilities | Tools / OS APIs |
| :--- | :--- | :--- |
| **Windows Agent** | Screen capture, input injection, app/UI/web control, study file reader | `flutter_webrtc` (`desktopCapturer` / DXGI), **`pywinauto`** (UI Automation), **`pyautogui` / Win32 `SendInput`**, **`Playwright`**, PowerShell, **`pystray`** (tray icon & kill switch) |
| **Android Agent** | Screen stream, remote touch/type, UI tree, background alerts | Kotlin plugin: **`MediaProjection`** (Android 14+ foreground service flow), **`AccessibilityService`**, **`NotificationListenerService`**, Android Intents, **`openWakeWord` / `Porcupine`** (optional) |
| **iOS Bridge** | Controller UI, view-only broadcast, Shortcuts/Siri, study companion | Swift plugin: **`ReplayKit` Broadcast Upload Extension** + App Group, **`App Intents`**, **APNs**, audio/CallKit session for active 1–2 hour voice study, Action Button trigger |

### Development, Security & DevOps Tools

| Category | Tools | Why Needed |
| :--- | :--- | :--- |
| **Local Dev on Windows** | VS Code / Antigravity, Flutter SDK, Python 3.12 + `uv`, Android Studio (SDK/NDK), Visual Studio Build Tools (C++ Desktop workload) | Builds Windows, Android, and Python services locally |
| **iOS Build Path** | **macOS + Xcode** OR **Codemagic / GitHub Actions (`macos-latest`)** | Apple requires Xcode on macOS to compile/sign iOS apps & `ReplayKit` extensions |
| **Security & Auth** | `flutter_secure_storage` (OS Keychain), short-lived **JWT**, **Ed25519** device keys, **WebRTC DTLS-SRTP**, **TLS 1.3** | Prevents unauthorized remote access or command hijacking |
| **Push / Wake-Up** | **FCM** (Android), **APNs** (iOS), WebSocket heartbeat (Windows) | Wakes sleeping devices for approvals, study reminders, and daily quiz prompts |
| **Hosting & Deployment** | **Docker + Docker Compose**, **VPS** or **LiveKit Cloud**, **Caddy/Nginx** (TLS), **coturn** (self-hosted TURN) | 24/7 internet reachability from anywhere |
| **Testing & Observability** | `pytest`, `flutter test`, **OpenTelemetry / structured JSON logs**, simulated 2-hour reconnect tests | Verifies long-session stability, latency, safety gates, and permissions |

---

## 4. Proposed Repository Structure

```text
sunflower/
├── plans/                       # Master plan, flowcharts, and Study Mode design (this folder)
├── apps/
│   └── client_flutter/          # Single Flutter app (Windows, Android, iOS)
│       ├── lib/
│       │   ├── core/            # Auth, LiveKit client, state, config
│       │   ├── voice/           # Human-like voice orb, transcript, barge-in, mute/pause
│       │   ├── study/           # Study Mode UI: topic board, notes, quiz/flashcards, timer
│       │   ├── remote/          # Remote screen viewer & coordinate mapping
│       │   ├── approvals/       # Permission cards, audit log, emergency kill switch
│       │   └── devices/         # Paired devices, capabilities, QR pairing
│       ├── android/             # Kotlin: MediaProjection + AccessibilityService
│       ├── ios/                 # Swift: ReplayKit extension + App Intents
│       └── windows/             # Windows runner + native capture/tray hooks
├── services/
│   ├── control_api/             # FastAPI: device pairing, JWT, presence, push, study CRUD
│   ├── voice_brain/             # livekit-agents + Gemini Live + Study Engine + Safety Gate
│   └── windows_agent/           # Python MCP executor (UIA, SendInput, Playwright, PDF/notes)
├── packages/
│   └── protocol/                # Shared JSON schemas (MCP tools, RPC envelopes, risk tiers)
├── infra/
│   ├── docker-compose.yml       # LiveKit, Redis, Postgres+pgvector, control_api, voice_brain
│   ├── livekit.yaml             # Signaling + TURN/STUN config
│   └── Caddyfile                # Automatic TLS reverse proxy
└── docs/
    └── specs/                   # Runtime API contracts & security policies
```

---

## 5. Phased Building Plan (8 Phases)

| Phase | Goal | Key Deliverables | Exit Check ("Done When...") |
| :--- | :--- | :--- | :--- |
| **Phase 0: Foundation & Setup** | Toolchain, monorepo skeleton, API keys | `sunflower/` skeleton, shared `protocol` schemas, Docker Compose (`postgres+pgvector`, `redis`, `control_api`), LiveKit Cloud or local LiveKit, `.env` keys | Token API mints valid LiveKit JWT; empty Flutter app runs on Windows & Android |
| **Phase 1: Human-Like Voice MVP** | Natural Jarvis-style conversation with Sunflower | `voice_brain` (`livekit-agents` + Gemini Live), Sunflower personality & prosody prompt, Flutter voice orb, barge-in interruption, basic Safe tools | Speak naturally from Windows or Android, interrupt mid-sentence, hear warm natural reply in < 1 s |
| **Phase 2: Study Mode Core (1–2 Hr Sessions)** | Unbroken human study partner on any topic | **`contextWindowCompression`**, **`GoAway` + `sessionResumption`** auto-reconnect, rolling summary memory, Socratic ask-tell-learn loop, PDF/notes ingestion, auto-generated Markdown notes & flashcards | Complete a continuous **90–120 min** voice study session with zero lost context, natural quizzing, and saved session summary + flashcards |
| **Phase 3: Windows Execution Agent** | Make Sunflower *do tasks* on your PC | `windows_agent` MCP server (apps, files, `pywinauto` UIA, `Playwright` web/docs, PowerShell), **Safety Gate** approvals, tray Kill Switch, open PDFs/diagrams while studying | From your **phone on cellular data**, say *"open my notes / summarize chapter 3 / open VS Code"* and watch Windows execute safely |
| **Phase 4: Remote Desktop (Phone → PC)** | Visual remote access to Windows from anywhere | `desktopCapturer` stream over LiveKit video + mouse/keyboard injection over data channel + coordinate scaling + touch gestures + clipboard sync | Control Windows desktop smoothly from a phone on 4G/5G (no local Wi-Fi/BT/cable) |
| **Phase 5: Android Bidirectional Control** | PC ↔ Android full control & mobile quizzes | Kotlin `MediaProjection` (Android 14+ compliant) + `AccessibilityService` tap/swipe/type + UI-tree reader + FCM wake alerts & daily spaced-repetition quiz pushes | View & control Android screen from Windows PC over the internet; trigger Android tasks by voice from PC |
| **Phase 6: iOS Companion & Automation** | Complete the 3-OS Sunflower ecosystem | Flutter iOS build (Mac or Codemagic CI), `ReplayKit` Broadcast Extension (view-only), `App Intents` + Siri Shortcuts + Action Button, APNs alerts, mobile Study Mode audio | iPhone runs 1–2 hr Study Mode + controls Windows PC; Windows PC views shared iPhone screen & syncs notes/flashcards/Shortcuts |
| **Phase 7: Vision, Long-Term Memory & Hardening** | Full Sunflower polish & 24/7 reliability | Screenshot vision fallback, `pgvector` cross-session memory ("last Tuesday you struggled with recursion"), optional wake word (PC/Android), device revocation, VPS deployment with TLS + TURN | Reliable 24/7 cloud reachability, revoked device loses access instantly, safety tests pass for all destructive actions |

---

## 6. Key Risks & Mitigations

- **Long Study Session Drops (10–60 min WebSocket caps):** Handled automatically via `contextWindowCompression` + `GoAway` pre-emptive reconnect + `sessionResumption` handle + Postgres rolling summary backup.
- **API Cost Creep During 1–2 Hr Daily Sessions:** Use **Gemini Live API** as default (significantly cheaper than OpenAI Realtime), add **push-to-talk / local VAD silence gating** so background noise isn't billed, display a subtle session-cost meter in Study Mode, and auto-pause after 5 minutes of silence.
- **iOS Build & Signing:** Compiling/signing iOS apps and `ReplayKit` extensions requires macOS/Xcode or cloud macOS CI (Codemagic / GitHub Actions) before Phase 6.
- **Safety of OS-Level Control:** Never expose unrestricted shell commands without the **Safety Gate**. Use allowlisted tools first and require explicit confirmation for deletes, shell commands, messages, or logins.
- **Mobile Background Limits & Carrier NAT:** Use Android foreground services + FCM/APNs wake pushes, and configure **TURN over TLS (TCP 443)** so 4G/5G carriers never block WebRTC connections.

---

## 7. Decisions Needed Before Phase 0

1. **Hosting:** Start with **LiveKit Cloud** free tier (fastest, built-in TURN) or **self-host** Docker + `coturn` on your own VPS?
2. **Voice Brain Model:** **Gemini Live API** (recommended for 1–2 hour study cost + unlimited compressed sessions) or **OpenAI Realtime API** or **modular STT + LLM + TTS** (custom voice)?
3. **Device Order & iOS Build Path:** Confirm **Windows + Android first**, then **iOS in Phase 6** — do you have access to a **Mac** or should we plan cloud macOS CI?
4. **Sunflower Voice & Tone:** Prefer calm Iron-Man Jarvis style (composed, crisp, slightly witty), warm friendly mentor style, or selectable tone presets in Study Mode?
5. **Scope for v1:** Confirm **personal single-user assistant** (paired devices only) rather than multi-user commercial accounts/billing.
