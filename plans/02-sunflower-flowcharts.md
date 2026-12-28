# Sunflower — Complete System Flowcharts

All visual architecture diagrams, voice & study session sequences, remote control flows, and safety state machines for **Sunflower**.

See companion docs: [01-sunflower-master-plan.md](./01-sunflower-master-plan.md) and [03-sunflower-study-mode-design.md](./03-sunflower-study-mode-design.md).

---

## 1. System Architecture Flowchart

```mermaid
flowchart TB
    subgraph Devices["User Devices (Anywhere on Internet)"]
        direction LR
        IPH["iPhone App (Flutter + Swift) - Controller, Study Voice, ReplayKit View, App Intents"]
        AND["Android App (Flutter + Kotlin) - Controller, Study Voice, MediaProjection, Accessibility"]
        WIN["Windows Agent (Flutter + Python) - UI, Input, UIA, PowerShell, Playwright, Study Files"]
    end

    subgraph Cloud["Cloud / Self-Hosted Infrastructure (Docker)"]
        direction TB
        AUTH["FastAPI Control Plane - Device Auth, JWT Tokens, Presence"]
        LK["LiveKit Media & Data Server - WebRTC + STUN/TURN Relay (DTLS-SRTP)"]
        BRAIN["Sunflower AI Voice Brain (livekit-agents) - VAD, Turn Detection, Gemini Live"]
        STUDY["Study Mode Engine - Compression, Reconnect, Socratic Loop, Flashcards"]
        ROUTER["Cross-Device Router & Safety Gate - Capability Registry + Approvals"]
        MEM[("PostgreSQL + pgvector + Redis - Memory, Study Notes, SRS Cards, Audit Logs")]
    end

    subgraph External["External Services"]
        LLM["Realtime Voice & Vision LLM APIs"]
        PUSH["APNs / FCM Push Notifications"]
        WEB["Web / Docs / Calendar / Smart Home APIs"]
    end

    IPH <-->|"HTTPS / WSS Auth"| AUTH
    AND <-->|"HTTPS / WSS Auth"| AUTH
    WIN <-->|"HTTPS / WSS Auth"| AUTH

    IPH <-->|"WebRTC Audio / Video / Data"| LK
    AND <-->|"WebRTC Audio / Video / Data"| LK
    WIN <-->|"WebRTC Audio / Video / Data"| LK

    LK <--> BRAIN
    BRAIN <--> LLM
    BRAIN <--> STUDY
    STUDY <--> MEM
    BRAIN <--> ROUTER
    ROUTER <--> MEM
    ROUTER <--> AUTH
    ROUTER --> PUSH
    ROUTER <--> WEB
    PUSH -.->|"Wake / Approval / Quiz Alert"| IPH
    PUSH -.->|"Wake / Approval / Quiz Alert"| AND
```

---

## 2. Voice Command to Cross-Device Task Sequence

Example: *"Sunflower, open the Q4 report on my PC, summarize it, and send the summary to my phone."*

```mermaid
sequenceDiagram
    actor User
    participant Phone as "iPhone / Android"
    participant LK as "LiveKit WebRTC"
    participant Brain as "Sunflower AI Brain"
    participant Gate as "Safety Gate & Router"
    participant Win as "Windows Agent (MCP)"

    User->>Phone: Speaks command (cellular 5G)
    Phone->>LK: Streams Opus audio
    LK->>Brain: Real-time audio frames
    Brain->>Brain: VAD + Speech-to-Speech Intent Plan
    Brain->>Gate: Tool call: windows.find_and_read("Q4 report")
    Gate->>Gate: Check device online & risk tier

    alt Sensitive or Destructive Action
        Gate->>Phone: Request approval card + voice prompt
        User->>Phone: Confirms ("Yes, approve")
        Phone->>Gate: Signed approval token
    end

    Gate->>LK: Dispatch signed MCP command to Windows
    LK->>Win: Data channel RPC
    Win->>Win: Locate file via OS API / UIA / Playwright
    Win-->>LK: Result payload (text / screenshot / status)
    LK-->>Brain: Tool result
    Brain->>Brain: Summarize & verify completion
    Brain-->>LK: Synthesized voice + structured card
    LK-->>Phone: Plays audio + displays summary card
```

---

## 3. 1–2 Hour Human-Like Study Session Loop ("Ask, Tell & Learn")

```mermaid
flowchart TB
    START["Start Study Session (Voice or Tap)"] --> LOAD["Load Topic, PDF/Slides, Past Weak Spots & Concept Graph"]
    LOAD --> GREET["Sunflower Greets & Sets Session Plan (e.g., 90 min goal)"]
    GREET --> MODE{"Active Study Beat"}

    MODE -->|"Explain"| EXP["Human-paced explanation + analogies + show diagram/page on PC"]
    MODE -->|"Ask (User)"| QNA["Answer follow-up naturally; allow instant barge-in interruption"]
    MODE -->|"Check (Sunflower)"| QUIZ["Socratic question or quick verbal quiz to verify recall"]
    MODE -->|"Practice"| PRAC["Walk through code, problem, or example step by step"]

    EXP --> TRACK["Update Concept Mastery & Live Notes"]
    QNA --> TRACK
    QUIZ --> EVAL{"Understood?"}
    PRAC --> TRACK

    EVAL -->|"Not Yet"| RETRY["Re-explain differently (simpler analogy) & log weak spot"]
    RETRY --> MODE
    EVAL -->|"Yes"| MASTER["Mark Concept Mastered & Generate Flashcard"]
    MASTER --> TRACK

    TRACK --> CHECK{"Time Up or User Says Done?"}
    CHECK -->|"Continue"| MODE
    CHECK -->|"End Session"| WRAP["Recap Learned vs Review Next + Save Markdown Notes & SRS Flashcards"]
    WRAP --> DONE["Schedule Spaced-Repetition Reminder on Phone"]
```

---

## 4. Seamless 1–2 Hour Voice Session Continuity & Reconnect Flow

Prevents the voice conversation from dropping at 10–60 minute WebSocket/context limits during long study sessions.

```mermaid
sequenceDiagram
    actor User
    participant Client as "Phone / PC (LiveKit)"
    participant Agent as "Sunflower Study Engine"
    participant DB as "Postgres + pgvector"
    participant Gemini as "Gemini Live API (Compressed)"

    User->>Client: 2-hour study session active
    Client->>Agent: Full-duplex Opus audio
    Agent->>Gemini: WebSocket stream (contextWindowCompression enabled)

    Note over Agent,Gemini: Every ~5 min, Agent writes rolling concept summary to DB
    Agent->>DB: Save transcript digest, concept state, resumption handle

    Gemini-->>Agent: Server sends GoAway (~60s warning before socket cap)
    Agent->>DB: Flush latest state & resumption handle
    Agent->>Gemini: Open fresh WebSocket in background with sessionResumption handle
    Gemini-->>Agent: Ready (history compressed & restored)
    Agent->>Agent: Atomic swap audio pipe (no drop heard by user)

    opt Handle Expired (Rare Network Failure)
        Agent->>DB: Fetch rolling summary + last 15 turns + active concept
        Agent->>Gemini: Re-seed fresh session seamlessly
    end

    User->>Client: Keeps talking naturally ("Wait, why did step 2 work?")
    Agent-->>Client: Responds with full continuity
```

---

## 5. Bidirectional Remote Desktop & Control Flow

```mermaid
flowchart LR
    CTRL["Controller Device (Mouse, Touch, Keyboard, Voice)"]
    NET["LiveKit / WebRTC Data + Video Channels (STUN P2P first, TURN relay fallback)"]

    CTRL -->|"Control events (x, y, drag, key, text)"| NET
    NET -->|"H.264 / VP8 screen video frames"| CTRL

    NET --> TARGET{"Target Device OS?"}

    TARGET -->|"Windows PC"| WIN_PATH["DesktopCapturer / DXGI video + SendInput / pywinauto (Full Control)"]
    TARGET -->|"Android Phone"| AND_PATH["MediaProjection video + AccessibilityService gestures (Full Control)"]
    TARGET -->|"iPhone (iOS)"| IOS_PATH["ReplayKit Broadcast (manual start) + App Intents / Sync (View + Trigger Only)"]
```

---

## 6. Safety Policy & Task Execution State Machine

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Listening: Wake Word / Action Button / Tap
    Listening --> Planning: End of Speech Detected
    Planning --> RiskCheck: Tool Call Generated

    state RiskCheck {
        [*] --> Classify
        Classify --> Safe: Read, explain, summarize, quiz, open app, clipboard
        Classify --> Sensitive: Send message, file edit, web submit
        Classify --> Destructive: Delete files, shell commands, shutdown, payments
    }

    Safe --> Executing: Auto-approved
    Sensitive --> AwaitingApproval: Prompt user (UI + Voice)
    Destructive --> AwaitingApproval: Explicit tap / PIN + Voice confirm

    AwaitingApproval --> Executing: Approved before timeout
    AwaitingApproval --> Cancelled: Denied or timeout
    Executing --> Verifying: Action returned
    Verifying --> SpeakingResult: Verified OK
    Verifying --> Planning: Recoverable error (retry max 2)
    Verifying --> Failed: Max retries or Kill Switch
    Executing --> Cancelled: Emergency Stop pressed
    SpeakingResult --> Idle
    Cancelled --> Idle
    Failed --> Idle
```
