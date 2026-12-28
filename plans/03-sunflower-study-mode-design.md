# Sunflower — Human-Like Conversation & Learning Design (1–2 Hour Sessions)

> **Unified Mode Update:** Separate "Assistant Mode", "Study Mode", and persona dropdowns (`classic`/`mentor`/`drill`) have been merged into **one single Sunflower voice experience**. Talk freely, learn naturally for 1–2 hours, and ask Sunflower to run everyday Windows tasks (`open_url`, `search_web`, `open_app`, `press_hotkey`, `type_text`, `list_windows`, `read_study_file`) right inside the same conversation without switching modes.

This document details how **Sunflower** keeps long **1–2 hour interactive voice sessions** natural, continuous, and connected to your notes/flashcards across Windows, Android, and iOS.

See companion docs: [01-sunflower-master-plan.md](./01-sunflower-master-plan.md) and [02-sunflower-flowcharts.md](./02-sunflower-flowcharts.md).

---

## 1. What Makes It Feel Human (Not a Robotic Chatbot)

1. **Instant Full-Duplex Barge-In:** You can interrupt Sunflower mid-sentence (*"Wait, slow down — explain that part with an example"*). It stops speaking within ~200 ms, listens, and pivots naturally without restarting the whole explanation.
2. **Natural Speaking Pacing & Prosody:** Using a **native speech-to-speech model (Gemini Live API)** keeps natural cadence, warmth, emphasis, and conversational phrasing instead of stiff read-aloud TTS.
3. **Configurable Persona Presets:**
   - **Sunflower Classic (Jarvis-like):** Calm, sharp, articulate, lightly witty, addresses questions directly and thinks aloud concisely with you.
   - **Warm Mentor:** Patient, encouraging, checks understanding gently, uses everyday analogies.
   - **Rapid Drill Coach:** Brisk pace for exam revision, rapid-fire questions, immediate correction.
4. **Short Turn Bias During Teaching:** Avoids 3-minute monologues. Explains one idea in ~20–40 seconds, then checks in naturally (*"Does that click so far, or want to see it on a real example?"*).
5. **Thinking Out Loud & Honesty:** If it doesn't know or needs to check your PDF/web first, it says *"Give me a second, pulling up page 14 on your PC..."* and uses async tool calling so the conversation never feels frozen.

---

## 2. Keeping a 1–2 Hour Session Unbroken (Technical Architecture)

Raw realtime audio APIs hit limits well before 2 hours if configured naively:
- **Gemini Live API** defaults to ~15 minutes (audio-only) / ~2 minutes (audio+video) unless compression is enabled, and individual WebSocket connections cap around **10–60 minutes** (sending a `GoAway` warning ~60 seconds before disconnect).
- **OpenAI Realtime API** caps single sessions at **60 minutes** and truncates old history once the input token window fills (~28,672 tokens).

### Sunflower's 4-Layer Continuity Mechanism (Default: Gemini Live API)

1. **Enable `contextWindowCompression`:** Server automatically compresses older audio/turn tokens using a sliding window so a logical session never overflows past 15 minutes.
2. **Handle `GoAway` + `sessionResumption`:** When the server signals ~60s before a socket recycle, Sunflower opens a fresh WebSocket in the background using the latest resumption handle (valid ~2 hours) and atomically swaps the audio pipe. You hear **zero drop**.
3. **External Rolling Summary (Every ~5 Minutes):** Independently of the voice API, a lightweight background task writes to PostgreSQL:
   - Topics covered so far
   - Key facts/formulas established
   - Mistakes or confusions you hit
   - Exact page/slide/file currently open on your PC
   - Last 15 cleaned text turns
4. **Disaster Fallback Re-Seed:** If the internet blips on cellular or a resumption handle expires, Sunflower spins up a fresh session seeded from the Postgres rolling summary and continues right where you left off.

---

## 3. "Ask, Tell & Learn" Teaching Loop

Sunflower runs a lightweight state machine behind the scenes during Study Mode:

1. **Kickoff (2–3 min):** Ask what you want to learn, your target duration (e.g., 60, 90, or 120 min), and how deep to go; optionally load PDF/slides/notes or pull weak topics from previous sessions.
2. **Explain Beat:** Break the topic into small chunks; push bullet points, equations, or diagrams onto the Flutter Study Board (and/or highlight the relevant page on your Windows PC).
3. **Ask / Clarify Beat:** Answer your interruptions and tangents naturally while keeping track of the main plan so it can bring you back (*"Nice tangent — back to step 3 whenever you're ready"*).
4. **Check / Quiz Beat (Active Recall):** Ask *you* to explain the concept back in your own words ("Feynman check") or give short scenario questions instead of passively reading notes at you.
5. **Practice Beat:** Walk through problems, math steps, or code together live on your Windows PC.
6. **Smart Wrap-Up (Last 5 min):** Summarize what clicked, list 2–3 things to revisit next time, export **clean Markdown notes** to your PC, save **spaced-repetition flashcards**, and optionally schedule a quick 5-minute phone voice quiz for the next day.

---

## 4. Cross-Device Study Workflow

- **Studying at your PC:** Talk hands-free via headset/mic while Sunflower opens PDFs/docs/browser diagrams on your Windows screen and logs live notes beside them.
- **Studying away from your PC (walk/commute on iPhone or Android):** Use Study Mode over cellular data — Sunflower speaks in your earbuds, reads summaries from files stored on your home PC (if awake), and saves flashcards to your shared cloud memory.
- **View-Synced Study Board:** On whichever device you hold, Sunflower pushes structured cards over the LiveKit data channel:
  - *Key Concept Card* (short visual summary while explaining)
  - *Quiz / Flashcard* (reveal answer on tap or by voice)
  - *Session Timer & Break Nudge* (optional gentle Pomodoro check-in, e.g., 5-min stretch break at minute 50)
  - *Mute / Think Pause* (lets you read or work silently without paying for streaming silence)

---

## 5. Memory & Study Data Schema (PostgreSQL + `pgvector`)

| Table | Key Fields | Purpose |
| :--- | :--- | :--- |
| `study_sessions` | `id`, `topic`, `persona`, `started_at`, `planned_minutes`, `status`, `rolling_summary`, `last_resumption_handle` | Persists 1–2 hour session state and resume pointers |
| `study_turns` | `id`, `session_id`, `role`, `text_transcript`, `embedding`, `created_at` | Searchable history without storing huge raw audio forever |
| `concepts` | `id`, `subject`, `title`, `mastery_score` (0–100), `weak_notes`, `last_reviewed_at`, `embedding` | Tracks what you know vs what you keep getting wrong |
| `flashcards` | `id`, `concept_id`, `front`, `back`, `ease_factor`, `interval_days`, `due_at` | Spaced-repetition review (SM-2 / FSRS style) |
| `study_materials` | `id`, `title`, `source_device`, `file_path`, `chunk_text`, `embedding` | Indexed PDFs, slides, and personal notes for RAG lookup |

---

## 6. Cost & Privacy Controls for 1–2 Hour Daily Use

- **Default Model Choice:** **Gemini Live API** (~\$3/1M input audio tokens, ~\$12/1M output audio tokens; rough estimate ~\$0.005/min input & ~\$0.018/min output). By comparison, flagship OpenAI Realtime costs roughly ~10× more for audio tokens (~\$32 in / ~\$64 out per 1M tokens) and caps sessions at 60 min.
- **Estimated Session Cost Order of Magnitude:** Note that exact bills vary with how much you talk vs listen and whether context compression/caching kicks in — build a **live per-session token/cost indicator** directly inside Study Mode so there are never surprises.
- **Automatic Silence Gating:** Local client-side VAD stops uploading empty background room noise during thinking pauses (e.g., while you read a page or solve a problem).
- **Screen Frame Control:** Only send PC screenshots/frames **on demand** (when you ask *"look at this equation on my screen"*), NOT continuous video streaming, because continuous audio+video hits context limits and cost far faster than audio-only.
- **Privacy Toggle:** Study Mode stores **text transcripts/summaries**, not permanent raw voice recordings, unless you explicitly choose to record a session.
