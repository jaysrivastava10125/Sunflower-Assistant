# Sunflower Phase 0–3 Core Backend & Windows Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and test Sunflower's foundational Python backend — shared protocol schemas, fail-closed safety gate, FastAPI device pairing/auth/token plane, 1–2 hour Study Mode continuity & memory engine, safe Windows MCP tool agent, and `livekit-agents` / Gemini Live voice brain adapter — all runnable and testable locally on Windows without Docker, Flutter, or paid API keys yet.

**Architecture:** A single `uv` Python 3.12 workspace containing one shared contract package (`packages/protocol`) and three focused services (`services/control_api`, `services/windows_agent`, `services/voice_brain`). SQLAlchemy runs on SQLite locally (`DATABASE_URL=sqlite+aiosqlite:///...` or sync `sqlite:///...`) and switches cleanly to PostgreSQL + `pgvector` in production via `DATABASE_URL`. LiveKit / Gemini Live transports sit behind small injectable interfaces so every continuity, `GoAway`, reconnect, and safety path is verified offline with automated tests before live credentials are added.

**Tech Stack:** Python 3.12 (managed via `uv`, avoiding the blocked Microsoft Store `python.exe` alias), Pydantic v2, FastAPI, SQLAlchemy 2.x (SQLite default, PostgreSQL-ready), PyJWT, `cryptography` (Ed25519), `pytest`, `httpx`, `livekit-api` / `livekit-agents` (optional live extras), `google-genai` (optional live extra), `pymupdf` (optional PDF extra).

**Spec:**
- [01-sunflower-master-plan.md](./01-sunflower-master-plan.md)
- [02-sunflower-flowcharts.md](./02-sunflower-flowcharts.md)
- [03-sunflower-study-mode-design.md](./03-sunflower-study-mode-design.md)

**Defaults Assumed (User Can Override):**
- Hosting target: **LiveKit Cloud** first (built-in TURN for 4G/5G); self-hosted Docker + `coturn` added in Phase 7.
- Primary voice model: **Gemini Live API** (`contextWindowCompression` + `GoAway` + `sessionResumption`).
- Device rollout: **Windows + Android first**, **iOS in Phase 6** (requires Mac/Xcode or cloud macOS CI).
- Tone default: **Sunflower Classic** (`classic`), with switchable `mentor` and `drill` presets.
- v1 scope: **Personal single-user** paired devices (no multi-tenant billing).

**Local Machine Reality (Checked 2026-12-28):**
- Installed: `git 2.53.0`, `uv 0.14.0`, `node v22.24.0`, `code`.
- Missing (needed only for later phases): `flutter`/`dart`, `adb`/Android SDK, `docker`.
- Note: `C:\Users\hp\AppData\Local\Microsoft\WindowsApps\python.exe` fails with `os error 1920`, so Task 1 provisions Python 3.12 via `uv python install 3.12` (or pins `.python-version`).

## Global Constraints

- Project name is **Sunflower** everywhere in package names, prompts, docs, and API titles.
- Connectivity model is **over the internet** (WebRTC + STUN/TURN relay); never assume USB, Bluetooth, or same-LAN discovery.
- Platform capability truth must be stored accurately: `ios` supports `view_only` screen broadcast and `app_intents`, never `remote_input`.
- Safety gate must **fail closed**: unknown tool names classify as `destructive`; sensitive and destructive actions never execute without a valid, unexpired, single-use signed approval bound to the exact tool name and argument hash.
- Emergency kill switch immediately halts execution and blocks queued or new tool calls until explicitly reset.
- Study Mode targets **1–2 hour unbroken voice sessions** using `contextWindowCompression`, `GoAway` pre-emptive `sessionResumption`, and external rolling summary fallback (last 15 turns + active concept + weak notes).
- Store **text transcripts and summaries**, never permanent raw audio recordings by default.
- Never commit secrets or `.env` files; keep all credentials in `.env` and document keys in `.env.example`.
- All core automated tests must run offline without live LiveKit or Gemini API credentials.

## Review Focus

1. **Path traversal & symlink escape on Windows study files** (`..\`, absolute paths outside root, mixed slashes, drive letters) — must be rejected cleanly with `PathAccessDenied`, never reading outside configured roots.
2. **Approval replay or parameter tampering** (reusing a valid token for a second call or changing `path` / `command` after approval) — must be rejected because approval tokens are single-use and bound to `(tool_name, args_sha256, device_id)`.
3. **Expired or missing `sessionResumption` handle during a 2-hour study session** — must fall back seamlessly to DB rolling summary + last 15 turns + active concept without crashing or wiping progress.
4. **Revoked device using a still-unexpired JWT** — `control_api` must reject requests immediately by checking live `revoked_at` status in the DB, not trusting the JWT signature alone.
5. **Kill switch triggered mid-flow or malformed/oversized tool payloads** — execution must stop cleanly, record an audit log entry, and never leak stack traces or partial writes.

---

### File Structure

```text
sunflower/
├── pyproject.toml                         # uv workspace root + pytest config
├── .python-version                        # "3.12"
├── .gitignore
├── .env.example
├── README.md                              # Setup, run, test, and Phase 4-6 prereqs
├── packages/
│   └── protocol/
│       ├── pyproject.toml
│       └── src/sunflower_protocol/
│           ├── __init__.py
│           ├── models.py                  # Device, capability, RPC, study enums/schemas
│           └── safety.py                  # Risk classifier, approval tokens, kill switch
├── services/
│   ├── control_api/
│   │   ├── pyproject.toml
│   │   └── src/sunflower_control_api/
│   │       ├── __init__.py
│   │       ├── config.py                  # Settings from env
│   │       ├── db.py                      # SQLAlchemy engine, session, Base
│   │       ├── orm.py                     # Device, PairingChallenge, AuditLog, Study* tables
│   │       ├── auth.py                    # Ed25519 verify, JWT mint/verify, revocation check
│   │       ├── study_repo.py              # Study sessions, turns, concepts, SM-2 flashcards
│   │       ├── livekit_tokens.py          # Optional LiveKit JWT minting
│   │       └── app.py                     # FastAPI routes
│   ├── windows_agent/
│   │   ├── pyproject.toml
│   │   └── src/sunflower_windows_agent/
│   │       ├── __init__.py
│   │       ├── sandbox.py                 # Safe root path validation & file helpers
│   │       ├── tools.py                   # Safe/sensitive/destructive tool registry
│   │       └── dispatcher.py              # Safety-gated MCP JSON-RPC executor
│   └── voice_brain/
│       ├── pyproject.toml
│       └── src/sunflower_voice_brain/
│           ├── __init__.py
│           ├── persona.py                 # classic / mentor / drill prompts
│           ├── study_engine.py            # Beat state machine, rolling summary, cost meter, markdown export
│           ├── ingestion.py               # Plain-text/Markdown + optional PDF chunker
│           ├── gemini_continuity.py       # Compression, GoAway, sessionResumption, re-seed fallback
│           └── agent.py                   # LiveKit Agents entrypoint (live mode)
└── tests/
    ├── test_protocol_models.py
    ├── test_safety_policy.py
    ├── test_control_api.py
    ├── test_study_repo.py
    ├── test_windows_agent.py
    ├── test_voice_brain.py
    └── test_end_to_end.py
```

---

### Task 1: Workspace Skeleton, Git Init, and Shared `sunflower_protocol` Models

**Files:**
- Create: `pyproject.toml`, `.python-version`, `.gitignore`, `.env.example`
- Create: `packages/protocol/pyproject.toml`, `packages/protocol/src/sunflower_protocol/__init__.py`, `packages/protocol/src/sunflower_protocol/models.py`
- Test: `tests/test_protocol_models.py`

**Interfaces:**
- Produces:
  - `DevicePlatform` (`windows`, `android`, `ios`)
  - `ScreenControlMode` (`full_control`, `view_only`, `none`)
  - `DeviceCapabilities(screen_share: bool, remote_input: bool, shell_exec: bool, app_intents: bool, notifications: bool, voice_wake_word: bool, screen_mode: ScreenControlMode)`
  - `default_capabilities_for(platform: DevicePlatform) -> DeviceCapabilities`
  - `RiskTier` (`safe`, `sensitive`, `destructive`)
  - `StudyPersona` (`classic`, `mentor`, `drill`)
  - `StudyBeat` (`kickoff`, `explain`, `ask`, `check`, `practice`, `wrap_up`)
  - `ToolCallEnvelope(call_id: str, device_id: str, tool_name: str, args: dict[str, Any], approval_token: str | None = None, requested_at: datetime)`
  - `ToolResultEnvelope(call_id: str, ok: bool, risk_tier: RiskTier, output: dict[str, Any] | None = None, error: str | None = None, executed_at: datetime)`
  - `StudyCardPayload(card_type: Literal["concept", "quiz", "flashcard", "timer", "status"], title: str, body: str, metadata: dict[str, Any])`
  - `compute_args_hash(tool_name: str, args: dict[str, Any]) -> str`

- [ ] **Step 1: Initialize git repo and provision Python 3.12 via `uv`**
  Run: `git init` and `uv python install 3.12` (create `.python-version` with `3.12`). Verify `uv run --python 3.12 python --version` prints `Python 3.12.x`.
- [ ] **Step 2: Write `pyproject.toml`, `packages/protocol/pyproject.toml`, `.gitignore`, `.env.example`**
  Include workspace members `packages/protocol`, `services/control_api`, `services/windows_agent`, `services/voice_brain`. Pin `pydantic>=2.7`, `pytest>=8`, `pytest-asyncio>=0.24` as base/dev dependencies.
- [ ] **Step 3: Write failing tests in `tests/test_protocol_models.py`**
  Test:
  - `default_capabilities_for(DevicePlatform.IOS)` has `remote_input is False`, `screen_mode == ScreenControlMode.VIEW_ONLY`, `app_intents is True`.
  - `default_capabilities_for(DevicePlatform.ANDROID)` and `DevicePlatform.WINDOWS` have `remote_input is True` and `screen_mode == ScreenControlMode.FULL_CONTROL`.
  - `compute_args_hash("a", {"x": 1, "y": 2}) == compute_args_hash("a", {"y": 2, "x": 1})` (canonical JSON key ordering).
  - `ToolCallEnvelope` rejects blank `tool_name` and extra unexpected keys (`extra="forbid"`).
- [ ] **Step 4: Run pytest to verify failure**
  Run: `uv run pytest tests/test_protocol_models.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'sunflower_protocol'`).
- [ ] **Step 5: Implement `packages/protocol/src/sunflower_protocol/models.py` and `__init__.py`**
  Use Pydantic v2 `BaseModel` with `ConfigDict(extra="forbid")`, canonical `json.dumps(..., sort_keys=True, separators=(",", ":"))` + SHA-256 in `compute_args_hash`.
- [ ] **Step 6: Run pytest to verify pass**
  Run: `uv run pytest tests/test_protocol_models.py -v`
  Expected: PASS.
- [ ] **Step 7: Commit**
  Run: `git add -A && git commit -m "feat: scaffold Sunflower workspace and shared protocol models"`

---

### Task 2: Safety Policy Engine, Approval Tokens & Kill Switch

**Files:**
- Create: `packages/protocol/src/sunflower_protocol/safety.py`
- Modify: `packages/protocol/src/sunflower_protocol/__init__.py`
- Test: `tests/test_safety_policy.py`

**Interfaces:**
- Consumes: `RiskTier`, `ToolCallEnvelope`, `compute_args_hash` from Task 1.
- Produces:
  - `TOOL_RISK_REGISTRY: dict[str, RiskTier]`
  - `classify_tool(tool_name: str) -> RiskTier` (unknown tool → `RiskTier.DESTRUCTIVE`)
  - `ApprovalService(secret: str, ttl_seconds: int = 120)`:
    - `issue(call: ToolCallEnvelope) -> str`
    - `verify_and_consume(token: str, call: ToolCallEnvelope) -> None` (raises `ApprovalError` on invalid signature, expiry, wrong `tool_name`/`device_id`/args hash, or replay)
  - `KillSwitch`:
    - `trigger(reason: str) -> None`, `reset() -> None`, `is_engaged -> bool`, `reason -> str | None`
  - `SafetyGate(approvals: ApprovalService, kill_switch: KillSwitch)`:
    - `authorize(call: ToolCallEnvelope) -> RiskTier` (raises `KillSwitchEngagedError` or `ApprovalError`)

- [ ] **Step 1: Write failing tests in `tests/test_safety_policy.py`**
  Test:
  - Known safe tools (`windows.get_system_info`, `windows.list_study_files`, `windows.read_text_file`, `windows.get_clipboard`) classify `RiskTier.SAFE` and pass without approval token.
  - Known sensitive tools (`windows.set_clipboard`, `windows.open_allowed_app`, `study.export_notes`) classify `RiskTier.SENSITIVE` and fail without token.
  - Known destructive tools (`windows.run_shell`, `windows.delete_file`) and **unknown tools** (`windows.unknown_cmd`) classify `RiskTier.DESTRUCTIVE` and fail closed without token.
  - Review Focus #2: Valid token fails if reused (single-use replay), fails if `args` are mutated by even 1 character, fails if `device_id` differs, and fails after TTL expiry (injectable clock).
  - Review Focus #5: When `KillSwitch.trigger("user abort")` is active, even `SAFE` calls raise `KillSwitchEngagedError` until `reset()` is called.
- [ ] **Step 2: Run pytest to verify failure**
  Run: `uv run pytest tests/test_safety_policy.py -v`
  Expected: FAIL.
- [ ] **Step 3: Implement `packages/protocol/src/sunflower_protocol/safety.py`**
  Use HMAC-SHA256 (`hmac.compare_digest`) + nonce stored in an in-memory consumed set (with injectable clock `now_fn`). No external network dependencies.
- [ ] **Step 4: Run pytest to verify pass**
  Run: `uv run pytest tests/test_safety_policy.py -v`
  Expected: PASS.
- [ ] **Step 5: Commit**
  Run: `git add packages/protocol tests/test_safety_policy.py && git commit -m "feat: add fail-closed safety gate, single-use approvals, and kill switch"`

---

### Task 3: FastAPI Control Plane — Pairing, Ed25519 Auth, Revocation & Token Minting

**Files:**
- Create: `services/control_api/pyproject.toml`
- Create: `services/control_api/src/sunflower_control_api/__init__.py`
- Create: `services/control_api/src/sunflower_control_api/config.py`
- Create: `services/control_api/src/sunflower_control_api/db.py`
- Create: `services/control_api/src/sunflower_control_api/orm.py`
- Create: `services/control_api/src/sunflower_control_api/auth.py`
- Create: `services/control_api/src/sunflower_control_api/livekit_tokens.py`
- Create: `services/control_api/src/sunflower_control_api/app.py`
- Test: `tests/test_control_api.py`

**Interfaces:**
- Consumes: `DevicePlatform`, `DeviceCapabilities`, `default_capabilities_for`, `RiskTier` from Task 1.
- Produces:
  - `Settings` loaded from env (`DATABASE_URL`, `SUNFLOWER_JWT_SECRET`, `SUNFLOWER_PAIRING_CODE`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`).
  - ORM tables: `Device`, `PairingChallenge`, `AuditLog` (plus Study tables added in Task 4).
  - `create_app(settings: Settings | None = None) -> FastAPI` with endpoints:
    - `GET /health`
    - `POST /pair/challenge` (creates one-time challenge nonce valid 300s)
    - `POST /pair/confirm` (verifies challenge + pairing code + Ed25519 public key signature over challenge nonce; registers device with platform-accurate capabilities; returns device JWT)
    - `GET /devices` (auth required; returns non-revoked devices + capabilities)
    - `DELETE /devices/{device_id}` (auth required; sets `revoked_at` immediately)
    - `POST /livekit/token` (auth required; returns LiveKit room JWT or HTTP 503 if LiveKit keys are not configured)
    - `GET /audit` (auth required; returns recent audit records)
  - `require_active_device` FastAPI dependency verifying JWT signature, expiry, **and** live `revoked_at is None` in DB.

- [ ] **Step 1: Add `services/control_api/pyproject.toml` and write failing tests in `tests/test_control_api.py`**
  Test (using FastAPI `TestClient` + temp SQLite DB + real Ed25519 keypair from `cryptography`):
  - Full pair flow: challenge → sign nonce with Ed25519 private key → confirm → receive JWT → `GET /devices` lists device with accurate OS capabilities (`ios` cannot have `remote_input=True`).
  - Bad signature, reused challenge, or wrong pairing code returns `401`.
  - Review Focus #4: After `DELETE /devices/{id}`, reusing that device's still-unexpired JWT immediately returns `401`.
  - `POST /livekit/token` returns `503` with clear message when LiveKit env vars are unset, and returns a signed JWT containing room/identity when test LiveKit keys are provided.
- [ ] **Step 2: Run pytest to verify failure**
  Run: `uv run pytest tests/test_control_api.py -v`
  Expected: FAIL.
- [ ] **Step 3: Implement `config.py`, `db.py`, `orm.py`, `auth.py`, `livekit_tokens.py`, `app.py`**
  Validate `ios` capabilities cannot escalate `remote_input` to `True` on server side. Implement HS256 JWT mint/verify via `PyJWT`, Ed25519 verification via `cryptography`, and LiveKit JWT minting using standard LiveKit claims (no network call needed!).
- [ ] **Step 4: Run pytest to verify pass**
  Run: `uv run pytest tests/test_control_api.py -v`
  Expected: PASS.
- [ ] **Step 5: Commit**
  Run: `git add services/control_api tests/test_control_api.py && git commit -m "feat: add FastAPI control plane with Ed25519 pairing, live revocation, and LiveKit tokens"`

---

### Task 4: Study Mode Storage, SM-2 Flashcards & Rolling Memory Repository

**Files:**
- Modify: `services/control_api/src/sunflower_control_api/orm.py` (add `StudySession`, `StudyTurn`, `Concept`, `Flashcard`, `StudyMaterial`)
- Create: `services/control_api/src/sunflower_control_api/study_repo.py`
- Modify: `services/control_api/src/sunflower_control_api/app.py` (add `/study/*` CRUD endpoints)
- Test: `tests/test_study_repo.py`

**Interfaces:**
- Consumes: `StudyPersona`, `StudyBeat` from Task 1; `Session` / ORM base from Task 3.
- Produces:
  - ORM tables matching `03-sunflower-study-mode-design.md`: `study_sessions`, `study_turns`, `concepts`, `flashcards`, `study_materials` (JSON-serialized embedding field on SQLite so PostgreSQL `pgvector` drops in cleanly later).
  - `sm2_schedule(ease_factor: float, interval_days: int, quality: int, now: datetime) -> tuple[float, int, datetime]` (quality 0..5).
  - `StudyRepository(session)`:
    - `create_session(topic, persona, planned_minutes, active_file=None) -> StudySession`
    - `append_turn(session_id, role, text_transcript) -> StudyTurn`
    - `update_checkpoint(session_id, rolling_summary, last_resumption_handle, current_beat, active_file=None) -> StudySession`
    - `get_resume_context(session_id, max_turns=15) -> dict[str, Any]`
    - `upsert_concept(subject, title, mastery_score, weak_notes="") -> Concept`
    - `add_flashcard(concept_id, front, back) -> Flashcard`
    - `review_flashcard(card_id, quality, now) -> Flashcard`
    - `list_due_flashcards(now) -> list[Flashcard]`
    - `complete_session(session_id, final_summary) -> StudySession`
  - REST endpoints: `POST /study/sessions`, `POST /study/sessions/{id}/turns`, `POST /study/sessions/{id}/checkpoint`, `GET /study/sessions/{id}/resume`, `POST /study/sessions/{id}/complete`, `GET /study/flashcards/due`, `POST /study/flashcards/{id}/review`.

- [ ] **Step 1: Write failing tests in `tests/test_study_repo.py`**
  Test:
  - Create 90-minute session (`classic`), log 20 turns, save checkpoint; `get_resume_context(session_id, max_turns=15)` returns `rolling_summary`, `last_resumption_handle`, `current_beat`, and **exactly the last 15 turns in chronological order**.
  - `sm2_schedule`: quality `5` increases interval (`0 -> 1 -> 6 -> >=15`), quality `1` resets interval to `1` and keeps `ease_factor >= 1.3`.
  - Due flashcards filter correctly by `due_at <= now`.
  - REST endpoints enforce `require_active_device` auth.
- [ ] **Step 2: Run pytest to verify failure**
  Run: `uv run pytest tests/test_study_repo.py -v`
  Expected: FAIL.
- [ ] **Step 3: Implement ORM models, `study_repo.py`, and `/study/*` routes**
  Store **text transcripts only** (no raw audio blobs). Keep `planned_minutes` bounded between `5` and `240` (supporting 1–2 hour sessions comfortably).
- [ ] **Step 4: Run pytest to verify pass**
  Run: `uv run pytest tests/test_study_repo.py -v`
  Expected: PASS.
- [ ] **Step 5: Commit**
  Run: `git add services/control_api tests/test_study_repo.py && git commit -m "feat: add Study Mode persistence, rolling context, and SM-2 flashcards"`

---

### Task 5: Safe Windows Execution Agent (MCP-Style Dispatcher)

**Files:**
- Create: `services/windows_agent/pyproject.toml`
- Create: `services/windows_agent/src/sunflower_windows_agent/__init__.py`
- Create: `services/windows_agent/src/sunflower_windows_agent/sandbox.py`
- Create: `services/windows_agent/src/sunflower_windows_agent/tools.py`
- Create: `services/windows_agent/src/sunflower_windows_agent/dispatcher.py`
- Test: `tests/test_windows_agent.py`

**Interfaces:**
- Consumes: `ToolCallEnvelope`, `ToolResultEnvelope`, `SafetyGate`, `RiskTier` from Tasks 1–2.
- Produces:
  - `PathAccessDenied(PermissionError)`
  - `resolve_safe_path(user_path: str, allowed_roots: list[Path]) -> Path` (uses `.resolve(strict=False)` + `is_relative_to` so symlinks & `..` escapes fail closed)
  - `WindowsToolContext(allowed_roots: list[Path], allowed_apps: dict[str, list[str]], clipboard_backend, app_launcher, shell_runner)`
  - `WindowsDispatcher(safety_gate: SafetyGate, ctx: WindowsToolContext, audit_callback=None)`:
    - `dispatch(call: ToolCallEnvelope) -> ToolResultEnvelope`
    - Handles: `windows.get_system_info`, `windows.list_study_files`, `windows.read_text_file`, `windows.get_clipboard`, `windows.set_clipboard`, `windows.open_allowed_app`, `windows.delete_file`, `windows.run_shell`.

- [ ] **Step 1: Write failing tests in `tests/test_windows_agent.py`**
  Test:
  - Review Focus #1: `resolve_safe_path` blocks `../secret.txt`, `C:\Windows\System32\drivers\etc\hosts`, mixed slash traversal `notes\..\..\secret.txt`, and symlinks/junctions resolving outside `allowed_roots`.
  - Safe file list & text read succeed inside `tmp_path/study_notes`, truncating oversized files cleanly at `max_bytes` instead of OOM.
  - `windows.open_allowed_app` rejects apps not in `allowed_apps` allowlist even with valid approval token.
  - `windows.delete_file` and `windows.run_shell` return `ToolResultEnvelope(ok=False)` when no approval token is attached, and succeed only when given a valid single-use approval token (and audit callback receives every attempt).
  - Review Focus #5: Kill switch stops execution cleanly and records `ok=False`, `error="kill_switch_engaged"` without exposing tracebacks.
- [ ] **Step 2: Run pytest to verify failure**
  Run: `uv run pytest tests/test_windows_agent.py -v`
  Expected: FAIL.
- [ ] **Step 3: Implement `sandbox.py`, `tools.py`, and `dispatcher.py`**
  Inject `clipboard_backend`, `app_launcher`, and `shell_runner` defaults (real Win32/subprocess only when called in live mode; pure fakes in tests).
- [ ] **Step 4: Run pytest to verify pass**
  Run: `uv run pytest tests/test_windows_agent.py -v`
  Expected: PASS.
- [ ] **Step 5: Commit**
  Run: `git add services/windows_agent tests/test_windows_agent.py && git commit -m "feat: add sandboxed Windows MCP agent with safety-gated dispatcher"`

---

### Task 6: Voice Brain — Persona, Study Engine, Document Ingestion & Gemini Live Continuity

**Files:**
- Create: `services/voice_brain/pyproject.toml`
- Create: `services/voice_brain/src/sunflower_voice_brain/__init__.py`
- Create: `services/voice_brain/src/sunflower_voice_brain/persona.py`
- Create: `services/voice_brain/src/sunflower_voice_brain/ingestion.py`
- Create: `services/voice_brain/src/sunflower_voice_brain/study_engine.py`
- Create: `services/voice_brain/src/sunflower_voice_brain/gemini_continuity.py`
- Create: `services/voice_brain/src/sunflower_voice_brain/agent.py`
- Test: `tests/test_voice_brain.py`

**Interfaces:**
- Consumes: `StudyPersona`, `StudyBeat`, `StudyCardPayload` from Task 1; `StudyRepository` interface (duck-typed or imported) from Task 4.
- Produces:
  - `build_system_prompt(persona: StudyPersona, mode: Literal["assistant", "study"], resume_context: dict | None = None) -> str`
  - `chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]`
  - `ingest_material(path: Path) -> list[str]` (supports `.md`, `.txt`, `.py`; optional `pymupdf` for `.pdf` with clear `ImportError` message if extra not installed)
  - `AudioCostMeter(in_rate_per_min: float = 0.005, out_rate_per_min: float = 0.018)` (records input/output seconds and computes estimated USD)
  - `StudyEngine`: manages active beat transitions (`kickoff -> explain -> ask -> check -> practice -> wrap_up`), triggers rolling summary every `summary_interval_seconds` (default `300`), builds `StudyCardPayload`, exports clean Markdown session notes.
  - `GeminiLiveConfigBuilder`: builds config dict enabling `contextWindowCompression` (sliding window) and `sessionResumption`.
  - `ContinuousLiveSession(transport_factory, study_repo, session_id, clock)`:
    - Handles `GoAway` event by opening a new transport with latest `sessionResumption` handle and performing atomic swap without dropping active state.
    - Review Focus #3: When handle fails/expires, falls back automatically to `study_repo.get_resume_context(session_id)` and re-seeds the fresh session with `rolling_summary` + last 15 turns + active concept.
  - `agent.py`: CLI entrypoint (`python -m sunflower_voice_brain.agent`) that validates `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `GEMINI_API_KEY` and prints actionable setup instructions instead of crashing if missing.

- [ ] **Step 1: Write failing tests in `tests/test_voice_brain.py`**
  Test:
  - `build_system_prompt` names the assistant **Sunflower**, switches voice tone between `classic`, `mentor`, and `drill`, enforces short conversational turns in `study` mode, and injects `rolling_summary` + last turns when resuming.
  - `chunk_text` splits long study text with overlap and preserves full coverage without empty chunks.
  - `AudioCostMeter` computes expected estimated cost for a 120-minute session (e.g., 30 min user speaking + 60 min Sunflower speaking + 30 min silent pause gated out).
  - `StudyEngine.export_markdown(...)` produces valid Markdown containing topic, learned concepts, weak spots, and generated flashcards.
  - `ContinuousLiveSession` with a fake async transport:
    1. Emits `GoAway` mid-session → verifies new socket opens with latest resumption handle and swaps cleanly with zero lost turns.
    2. Simulates expired handle error on reconnect → verifies automatic fallback re-seed using `rolling_summary` + last 15 turns from `study_repo`.
  - `GeminiLiveConfigBuilder` enables both `contextWindowCompression` and `sessionResumption`.
- [ ] **Step 2: Run pytest to verify failure**
  Run: `uv run pytest tests/test_voice_brain.py -v`
  Expected: FAIL.
- [ ] **Step 3: Implement `persona.py`, `ingestion.py`, `study_engine.py`, `gemini_continuity.py`, and `agent.py`**
  Keep `livekit-agents` and `google-genai` imported lazily inside `agent.py` live runner so all tests and local tooling work cleanly offline.
- [ ] **Step 4: Run pytest to verify pass**
  Run: `uv run pytest tests/test_voice_brain.py -v`
  Expected: PASS.
- [ ] **Step 5: Commit**
  Run: `git add services/voice_brain tests/test_voice_brain.py && git commit -m "feat: add Sunflower voice brain, study engine, and Gemini Live continuity manager"`

---

### Task 7: End-to-End Flow Test, Full Verification & Windows Local Setup Guide

**Files:**
- Create: `tests/test_end_to_end.py`
- Create: `README.md`
- Modify: `.env.example` (verify every setting matches `config.py` and `agent.py`)
- Modify: `plans/README.md` (add link to `04-phase-0-2-backend-implementation-plan.md`)

**Interfaces:**
- Consumes: All public APIs from Tasks 1–6.
- Produces: One passing end-to-end automated flow covering pairing → study session → `GoAway` reconnect + fallback re-seed → safe Windows study file read → blocked destructive call → approved destructive call → kill switch → device revoke → Markdown export + SM-2 due flashcard.

- [ ] **Step 1: Write `tests/test_end_to_end.py`**
  Run the full lifecycle in one test without external network calls or live API keys.
- [ ] **Step 2: Run the entire test suite**
  Run: `uv run pytest -v`
  Expected: All tests across Tasks 1–7 PASS.
- [ ] **Step 3: Run smoke check on `agent.py` missing-env guard**
  Run: `uv run python -m sunflower_voice_brain.agent`
  Expected: Exits cleanly with a clear checklist of required env vars (`LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `GEMINI_API_KEY`).
- [ ] **Step 4: Write `README.md` with exact Windows commands (`uv run uvicorn ...`, `uv run pytest -v`) and prerequisites for Phases 4–6 (`flutter`, Android Studio/`adb`, LiveKit Cloud, Gemini API key, Mac/Codemagic for iOS). Update `plans/README.md`.**
- [ ] **Step 5: Commit**
  Run: `git add tests/test_end_to_end.py README.md .env.example plans/README.md && git commit -m "test: add end-to-end Sunflower flow test and local setup guide"`

---

## Self-Review Check

- **Spec coverage:** Naming (`Sunflower`), platform capability truth (`ios` view-only + `app_intents`), internet-only relay config (`LiveKit` tokens), safety gate (3 tiers + kill switch + audit logs), pairing/revocation, **1–2 hour human-like Study Mode** (`classic`/`mentor`/`drill`, `contextWindowCompression`, `GoAway` + `sessionResumption`, rolling summary fallback, SM-2 flashcards, cost meter, Markdown export), Windows safe MCP agent — all covered. Later phases (Flutter UI, DXGI WebRTC video stream, Kotlin `MediaProjection`/`AccessibilityService`, Swift `ReplayKit`/`App Intents`, Docker/VPS deployment) intentionally belong in separate follow-on plans once the backend foundation is green and missing SDKs (`flutter`, `adb`, `docker`, macOS CI) are installed.
- **Type consistency:** `DevicePlatform`, `ScreenControlMode`, `DeviceCapabilities`, `RiskTier`, `StudyPersona`, `StudyBeat`, `ToolCallEnvelope`, `ToolResultEnvelope`, `StudyCardPayload`, `compute_args_hash`, `SafetyGate`, `ApprovalService`, `KillSwitch`, `StudyRepository`, `ContinuousLiveSession` match across all tasks.
- **Review Focus coverage:** All 5 failure modes have dedicated assertions in Tasks 2, 3, 5, and 6.
