# Sunflower

**Sunflower** is a cross-platform (Windows, Android, iOS) human-like voice AI companion, **1–2 hour interactive Study Mode partner**, and **internet-based remote device controller** (no cable, Bluetooth, or same-Wi-Fi requirement).

See the main planning documents and flowcharts in [`plans/`](./plans/README.md).

## What Is Built Right Now (Core Backend Foundation)

- **`packages/protocol`** (`sunflower_protocol`): Typed device/capability schemas (enforcing iOS `view_only` vs Android/Windows `full_control`), canonical tool call hashes, fail-closed `SafetyGate`, single-use HMAC-signed approvals, and emergency `KillSwitch`.
- **`services/control_api`** (`sunflower_control_api`): FastAPI server with Ed25519 challenge/response device pairing, HS256 JWT auth with live DB revocation checks, optional LiveKit room JWT minting, audit log, and Study Mode persistence (sessions, transcripts, concepts, SM-2 flashcards).
- **`services/windows_agent`** (`sunflower_windows_agent`): Sandboxed, safety-gated Windows MCP-style tool dispatcher (safe path traversal protection, allowlisted apps, study file reader, clipboard, approval-gated delete/shell, kill switch).
- **`services/voice_brain`** (`sunflower_voice_brain`): Human-like Sunflower persona prompts (`classic`, `mentor`, `drill`), Study Mode beat engine, text/Markdown/optional-PDF chunking, audio cost meter, Markdown study export, and Gemini Live continuity manager (`contextWindowCompression`, `GoAway`, `sessionResumption`, and DB rolling-summary fallback).

## Run Locally on Windows (`D:` Drive Only)

All Python tooling is installed under `D:\sunflower-tools\` and `D:\idea format\.venv`:

```powershell
# Run full automated test suite (offline, zero API keys needed)
& "D:\idea format\.venv\Scripts\pytest.exe" -v

# Run Flutter client unit tests (Windows/Android/iOS capability & API client)
$env:PUB_CACHE='D:\sunflower-tools\pub-cache'
& "D:\sunflower-tools\flutter\bin\flutter.bat" --no-version-check test apps/client_flutter

# Check live voice brain environment readiness
& "D:\idea format\.venv\Scripts\python.exe" -m sunflower_voice_brain.agent

# Start both Control API + Windows Agent + Web Console (http://127.0.0.1:8000/ui)
Copy-Item .env.example .env
& "D:\idea format\.venv\Scripts\python.exe" scripts\run_local.py
```

## Downloads Needed Only for Later Phases

Nothing below is downloaded yet — wait until you are ready for each phase, and install on `D:\`:

- **Live Voice & PDF Study Mode:** `livekit-agents`, `google-genai`, `pymupdf` + LiveKit Cloud & Gemini API keys in `.env`.
- **Cross-Platform App & Phone Remote Control (Phases 4–5):** Flutter SDK + Android Studio / Android SDK (`adb`) for Windows & Android apps.
- **iOS Companion App (Phase 6):** Requires macOS + Xcode or a cloud macOS CI runner (Codemagic / GitHub Actions).
- **24/7 Self-Hosting (Phase 7):** Docker + `coturn` + PostgreSQL (`pgvector`) on a VPS.
