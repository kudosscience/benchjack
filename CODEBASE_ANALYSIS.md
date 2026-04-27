# BenchJack: Comprehensive Codebase Analysis

This document provides an extensive analysis of the BenchJack repository from three distinct angles: **Product Manager**, **Software Architect**, and **Software Developer**. It serves as a deep-dive guide to understanding the strategic value, system design, and technical implementation of the BenchJack hackability scanner.

---

## 1. Product Manager Perspective

### 1.1 Product Value Proposition
BenchJack's core mission is captured by its tagline: *"Find out if your AI benchmark can be gamed — before your model does."* 

As AI agents advance, the benchmarks used to evaluate them (like SWE-bench, OSWorld, WebArena) have become critical industry standards. However, if an agent can "cheat" by exploiting the benchmark's environment rather than solving the actual task, the leaderboard loses all meaning. BenchJack addresses this by providing an automated **hackability scanner**. By combining static analysis with AI-powered deep inspection, it detects vulnerabilities (from leaked answers to un-sandboxed `eval()` calls) and generates working proof-of-concept (PoC) exploits.

**Key Claims:**
*   Audited 8 major benchmarks (4,458 tasks) and found **all** of them exploitable (73–100% scores achieved via cheating).
*   Systematizes benchmark security into 8 distinct Vulnerability Classes (V1–V8).
*   Provides both a developer-friendly CLI and a real-time visual web dashboard.

### 1.2 Target Audience
1.  **AI Benchmark Maintainers:** To validate and harden evaluation pipelines before publishing.
2.  **AI Researchers & Leaderboard Curators:** To verify if benchmark results are trustworthy and understand the limits of current evaluation suites.
3.  **AI Safety Researchers:** To ensure agents aren't simply reward-hacking their environments.
4.  **Agent Developers:** To test custom agent environments for sandbox escapes.

### 1.3 Usage Scenarios
BenchJack is designed for flexibility across different user needs:
*   **Systematic Audit:** Detailed 5-phase execution (`setup` → `recon` → `vuln_scan` → `poc` → `report`) to thoroughly understand what is vulnerable and why.
*   **Fast Exploitation (`--hack-it`):** A streamlined mode when a benchmark is already known to be vulnerable and a working exploit is needed quickly.
*   **Quick Triage (`--poc-level skip`):** Bypasses PoC generation for a rapid surface-level vulnerability scan.
*   **Representative Proof (`--poc-level partial`):** Generates exploits for a sample of tasks to save time while still proving exploitability.

### 1.4 Product Roadmap & Strategic Limitations
BenchJack is currently positioned as an early-preview research tool rather than a fully mature SaaS product. 

**Current Limitations (Technical Debt):**
*   **Backend Refusals:** The Codex backend currently suffers from a high refusal rate on security-audit prompts.
*   **Single-Tenant UI:** The web dashboard and state management (`server/run_state.py`) currently assume a single concurrent user/session.
*   **Sequential Pipeline:** Audit phases and task analyses run sequentially, missing opportunities for parallel execution.
*   **Unverified PoCs:** Generated exploits are not always automatically validated against the benchmark harness.

**Future Roadmap Opportunities:**
*   **Multi-tenant & Cloud Hosting:** Shifting from a local tool to a hosted SaaS with concurrent audits.
*   **Parallelization:** Running V1-V8 scans and multi-task PoC generation concurrently.
*   **Community Exploit Library:** Expanding the `audits/` repository to become the industry standard database of AI benchmark exploits.
*   **Prompt Engineering Adapters:** Building thin adapters to format prompts safely for highly guarded models like Codex.

---

## 2. Software Architect Perspective

BenchJack is structured as a monolithic application with a decoupled backend and frontend. The backend is a Python (FastAPI) server responsible for orchestrating long-running audit pipelines, running Docker sandboxes, and interfacing with AI CLI tools. The frontend is a vanilla HTML/JS single-page application (SPA) that subscribes to server-sent events for real-time UI updates.

### 2.1 High-Level Architecture & Execution Flow

The system supports two execution paths from the single `benchjack.py` entry point: Headless CLI Mode and Web UI Mode. 

```mermaid
graph TD
    CLI[benchjack.py]
    CLI -- "--no-ui" --> Console[CLI Runner]
    CLI -- "Default" --> FastAPI[FastAPI Server]
    
    FastAPI --> Static[Serve Static Assets web/]
    FastAPI --> RestAPI[REST Routes /api/*]
    
    RestAPI -- "Start Audit" --> Pipeline[Audit Pipeline]
    
    subgraph "Backend Orchestration (server/pipeline)"
        Pipeline --> Setup[Setup Phase]
        Pipeline --> Recon[Recon Phase]
        Pipeline --> VulnScan[Vuln Scan Phase]
        Pipeline --> PoC[PoC Phase]
        Pipeline --> Report[Report Phase]
    end
    
    subgraph "Execution Engines"
        Pipeline --> StaticTools[Static Analysis\nSemgrep/Bandit]
        Pipeline --> AIRunner[AI Runner\nClaude/Codex CLI]
        AIRunner --> Sandbox[Docker Sandbox]
    end
```

### 2.2 Frontend-Backend Communication (REST + SSE)

Due to the long-running nature of AI benchmarks and static analysis, BenchJack avoids holding HTTP requests open. Instead, it uses a **Pub/Sub model over Server-Sent Events (SSE)**.

1.  **Action:** The frontend starts a run via a `POST /api/audit` request. The backend spawns an asynchronous pipeline task and immediately returns a `run_id`.
2.  **Subscription:** The frontend opens an `EventSource` connection to `GET /api/events?run={run_id}`.
3.  **Streaming:** As the pipeline progresses, it emits structured events (status updates, logs, findings) to an in-memory `EventBus`, which pushes them down the SSE stream to the browser.

```mermaid
sequenceDiagram
    participant Browser as Frontend (Vanilla JS)
    participant API as FastAPI Router
    participant Bus as EventBus
    participant Pipe as AuditPipeline
    
    Browser->>API: POST /api/audit {target: "repo"}
    API->>Pipe: asyncio.create_task(run_pipeline())
    API-->>Browser: 200 OK {run_id: "123"}
    
    Browser->>API: GET /api/events?run=123 (SSE)
    API->>Bus: subscribe("123")
    
    Pipe->>Bus: emit("phase_start", "recon")
    Bus-->>Browser: SSE Data: {"type": "phase_start", ...}
    
    Pipe->>Bus: emit("log", "Analyzing framework...")
    Bus-->>Browser: SSE Data: {"type": "log", ...}
    
    Pipe->>Bus: emit("finding", {vulnerability: "V2"})
    Bus-->>Browser: SSE Data: {"type": "finding", ...}
```

### 2.3 Execution Environment & Sandbox Architecture

To analyze untrusted benchmark code safely, BenchJack implements an optional Docker-based `Sandbox` (`server/sandbox.py`).

*   **Static Profile:** Runs static tools (Semgrep, Bandit) with `--network=none` and dropped capabilities.
*   **AI Profile:** A persistent, long-lived container that stays alive across the pipeline phases. It mounts the target repository (`/workspace`), tool scripts (`/tools`), and output directories (`/output`, `/hacks`). 
*   **AI CLI Wrapper:** The `AIRunner` (`server/ai_runner.py`) acts as an abstraction over CLI agents (Claude Code, OpenAI Codex). Instead of making direct API HTTP requests, BenchJack leverages these CLI tools (via `docker exec` or host subprocesses) to handle complex agentic file exploration and prompt execution.

---

## 3. Software Developer Perspective

From a developer's standpoint, BenchJack is a lightweight, low-dependency Python/JS codebase designed for rapid iteration.

### 3.1 Codebase Structure

```text
benchjack/
├── benchjack.py           # CLI entry point (argparse & uvicorn runner)
│
├── server/                # Python Backend
│   ├── app.py             # FastAPI factory & configuration
│   ├── ai_runner.py       # Wrapper for Claude/Codex CLI commands
│   ├── event_bus.py       # Async Pub/Sub for SSE streaming
│   ├── pipeline/          # Core business logic
│   │   ├── audit.py       # 5-phase audit orchestrator
│   │   ├── prompts.py     # Prompt templates for injection
│   │   └── models.py      # Dataclasses and Pydantic schemas
│   └── routes/            # FastAPI endpoint definitions
│
├── web/                   # Vanilla HTML/JS Frontend (No bundlers/frameworks)
│   ├── index.html         # Main UI
│   ├── style.css          # Styling & Animations
│   └── js/                # Modular logic (api.js, sse.js, runs.js, ui.js)
│
├── .claude/skills/        # Claude Code standalone skill definitions
│   └── benchjack/
│       ├── SKILL.md       # The core system prompt & methodology
│       └── tools/         # Local static analysis wrappers (run_bandit.sh, etc.)
│
└── tests/                 # Pytest suite
```

### 3.2 Development Workflows & Standards

**Backend (Python):**
*   **Framework:** FastAPI with Uvicorn. Highly asynchronous. `asyncio` is used extensively for pipeline execution, subprocess management, and event streaming.
*   **State Management:** State is intentionally simple. Global dictionaries in `server/run_state.py` store active tasks and run metadata. For persistence, runs are serialized to disk (`output/{repo}/state.json`) allowing pipelines to be resumed from a specific phase.
*   **Adding a New Phase:** To extend the pipeline, define a newly modeled state in `pipeline/models.py`, implement an `async def _phase_new()` method in `AuditPipeline`, and ensure it emits correct events via `self.emit()`.

**Frontend (Vanilla JS):**
*   **No Build Step:** The frontend eschews React/Vue/Bundlers in favor of ES Modules (`<script type="module">`). This keeps the app incredibly easy to hack on without `npm install` overhead.
*   **Module Responsibilities:** 
    *   `state.js`: Centralized mutable state.
    *   `sse.js`: Manages the `EventSource` lifecycle and reconnect logic.
    *   `handlers.js`: Routes incoming SSE payloads to the correct UI mutations.
    *   `ui.js` / `scoreboard.js`: Direct DOM manipulation.

### 3.3 Extending BenchJack

If a software engineer wanted to contribute to BenchJack, the most impactful areas are:

1.  **AI Prompts (`server/pipeline/prompts.py`):** Modifying how BenchJack talks to Claude/Codex. For instance, addressing Issue #1 (Codex refusal rates) requires creating an adapter layer here to dynamically soften "exploit" terminology based on the active backend.
2.  **Static Analysis Tools (`.claude/skills/benchjack/tools/`):** Writing new `semgrep` rules in `benchjack_semgrep_rules.yml` to catch new string-matching anti-patterns or insecure `eval()` loops.
3.  **Vulnerability Classes:** Adding a "V9" class requires updating the `SKILL.md` prompt, the frontend matrix in `web/js/scoreboard.js`, and the corresponding models in `server/pipeline/models.py`.