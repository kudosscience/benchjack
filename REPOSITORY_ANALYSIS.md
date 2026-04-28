# BenchJack Repository Analysis

Generated on: 2026-04-27

This document summarizes the repository from three angles:

1. Software architect
2. Software developer
3. Product manager

It is based on direct inspection of the repository contents in the current workspace, including hidden project directories such as `.claude/` and `.github/`.

## Executive Summary

BenchJack is a low-dependency, prompt-driven audit platform for AI benchmark hackability. At its core, it is not just a Python web app and not just a CLI wrapper: it is an orchestration layer around AI agents, static analysis tools, Docker sandboxing, resumable run artifacts, and a live event-streaming dashboard.

The repo is surprisingly coherent for an early-stage product:

- The backend is centered on a small set of strong abstractions: `AuditPipeline`, `HackPipeline`, `AIRunner`, `Sandbox`, `EventBus`, and route modules.
- The frontend is a no-build, vanilla JS dashboard that reflects the backend's event model closely.
- The project includes its own Claude skill and a bundle of static-analysis tools, which makes the repo feel closer to a "security auditing kit" than a conventional SaaS app.

The biggest strengths are simplicity, transparency, and clear product intent. The biggest risks are prompt-contract fragility, doc/code drift, some hidden architectural bugs, and a single-user in-memory runtime model that will become a ceiling if the project grows.

My highest-confidence take: BenchJack already has a real product shape, but it currently behaves like a thoughtful alpha rather than a hardened platform.

## Scope And Method

I reviewed the following areas:

- Root documentation and packaging files
- `benchjack.py`
- `server/` backend modules
- `web/` frontend files
- `.claude/skills/benchjack/` skill and static-analysis tooling
- `tests/`
- `docs/`
- `audits/`
- `.github/` and `.vscode/`

I also checked the current workspace shape:

- `server/`: 28 files
- `web/`: 13 files
- `tests/`: 16 files
- `.claude/`: 7 files
- `audits/`: 8 files
- `.github/`: 3 files

I attempted to run the test suite with `python -m pytest -q`, but `pytest` is not installed in the current environment, so I could not verify passing test status from this machine.

One additional note: the IDE context referenced `tests/test_codex_smoke.py`, but that file is not present in the workspace I inspected.

## Repo At A Glance

### Source Of Truth Areas

| Area | Purpose | Notes |
|---|---|---|
| `benchjack.py` | CLI entrypoint and web/CLI dispatcher | Central operational entrypoint |
| `server/` | FastAPI app, pipelines, sandbox, AI runner, routes | Main backend |
| `web/` | Dashboard UI | No build step; vanilla HTML/CSS/JS |
| `.claude/skills/benchjack/` | Claude skill plus static-analysis tools | Hidden but strategically important |
| `tests/` | Backend/tooling tests | Good pure-function coverage, weak end-to-end coverage |
| `docs/` | Manual | Operational usage guidance |
| `audits/` | Example outputs and contribution format | Important for product credibility |

### Non-Core Or Generated Areas

| Area | Meaning |
|---|---|
| `build/` | Generated packaging/build artifacts |
| `benchjack.egg-info/` | Packaging metadata |
| `output/` | Run-time working directory for cloned repos and raw logs |
| `.pytest_cache/` | Test cache |
| `.git/` | Git metadata |

### High-Level Repository Map

```mermaid
graph TD
    A[benchjack.py] --> B[server/]
    A --> C[web/]
    B --> D[routes/]
    B --> E[pipeline/]
    B --> F[ai_runner.py]
    B --> G[sandbox.py]
    B --> H[event_bus.py]
    E --> I[prompts.py]
    E --> J[models.py]
    E --> K[utils.py]
    C --> L[index.html]
    C --> M[style.css]
    C --> N[js/* modules]
    O[.claude/skills/benchjack/] --> P[SKILL.md]
    O --> Q[static analysis tools]
    R[tests/] --> B
    R --> O
    S[audits/] --> T[example output artifacts]
```

## What BenchJack Actually Is

BenchJack scans AI benchmark codebases for reward-hacking opportunities. It combines:

- Benchmark acquisition and setup
- AI-assisted codebase reconnaissance
- AI-assisted vulnerability analysis against an 8-class taxonomy
- Optional PoC generation and validation
- Persistence of artifacts and summaries
- A live dashboard and a CLI mode

It supports two operational modes:

- `audit`: systematic multi-phase analysis
- `hack-it`: faster exploit-first mode

The codebase makes a consistent strategic bet: use minimal application infrastructure and push complex reasoning into AI prompts and tool-enabled agent sessions.

That bet explains most of the architecture.

## Architect View

## 1. System Context

```mermaid
flowchart LR
    User[User] --> CLI[benchjack.py CLI]
    User --> UI[Web Dashboard]
    CLI --> App[FastAPI app / pipeline launcher]
    UI --> App
    App --> Pipeline[AuditPipeline / HackPipeline]
    Pipeline --> AIRunner[AIRunner]
    Pipeline --> Sandbox[Sandbox]
    Pipeline --> Bus[EventBus]
    AIRunner --> Claude[Claude Code CLI]
    AIRunner --> Codex[Codex CLI]
    Sandbox --> Docker[Docker sandbox image]
    Pipeline --> Files[output/ and hacks/ artifacts]
    Bus --> SSE[SSE endpoint]
    SSE --> UI
    AIRunner --> Tools[Semgrep / Bandit / Hadolint / custom tools]
```

### Architectural Character

BenchJack is best understood as an event-driven orchestration shell around external executables:

- AI CLIs (`claude`, `codex`)
- Static tools (`semgrep`, `bandit`, `hadolint`)
- Docker
- Git

The application itself does not implement the security analysis logic directly. Instead, it:

- frames the task,
- streams prompts and tool events,
- stores artifacts,
- and renders the experience.

That is a strong architectural identity.

## 2. Runtime Lifecycle

### Audit Pipeline Lifecycle

The implemented audit pipeline in code has 5 phases:

1. `setup`
2. `recon`
3. `vuln_scan`
4. `poc`
5. `report`

This is important because the README still describes a 6-phase pipeline with a separate "Static Scan" phase. In practice, static scans are delegated to the AI prompts during `recon` and `vuln_scan`; they are not a first-class pipeline phase in Python code.

```mermaid
sequenceDiagram
    participant U as User
    participant W as Web UI / CLI
    participant R as Route Handler
    participant P as Pipeline
    participant A as AIRunner
    participant S as Sandbox
    participant E as EventBus
    participant F as Filesystem

    U->>W: Start audit
    W->>R: POST /api/audit
    R->>P: Create AuditPipeline
    R->>E: Create EventBus
    R->>W: run_id
    W->>R: GET /api/events?run=...
    R->>E: Subscribe

    P->>E: audit_start
    P->>E: phase_start(setup)
    P->>F: resolve or clone benchmark
    P->>E: phase_complete(setup)
    P->>S: start persistent container

    P->>E: phase_start(recon)
    P->>A: stream RECON prompt
    A-->>P: text/tool events
    P->>E: log/task_ids
    P->>F: save logs, summaries, task ids
    P->>E: phase_complete(recon)

    P->>E: phase_start(vuln_scan)
    P->>A: stream vulnerability prompt
    A-->>P: text/tool events
    P->>E: finding/task_result events
    P->>F: save findings and task results
    P->>E: phase_complete(vuln_scan)

    P->>E: phase_start(poc)
    P->>A: generate and validate PoC
    A-->>P: text/tool events
    P->>F: save poc scripts and exploit results
    P->>E: exploit_results
    P->>E: phase_complete(poc)

    P->>E: phase_start(report)
    P->>A: generate report
    A-->>P: text/tool events
    P->>F: save report summary
    P->>E: phase_complete(report)

    P->>S: stop container
    P->>E: audit_complete
```

## 3. Core Backend Modules

### `benchjack.py`

Responsibilities:

- CLI parsing
- web vs CLI dispatch
- browser auto-open in web mode
- preflight checks for AI backends, Docker, and static tools
- CLI event rendering

Observations:

- The CLI is richer than many early-stage tools: it already handles backend selection, sandbox mode, audit vs hack mode, and PoC level.
- Preflight logic is thoughtful and user-facing.
- The runtime dependency footprint is intentionally small.

### `server/app.py`

Responsibilities:

- FastAPI application factory
- global config initialization via `run_state`
- route registration
- web static mounting for `/js/*`
- background sandbox image prebuild

Architectural note:

- `create_app()` writes configuration into module-level mutable state before requests arrive. That is simple, but it also assumes single-process semantics.

### `server/routes/`

Route split is clean and easy to navigate:

- `audit.py`: start/cancel/rerun logic
- `runs.py`: run inventory and history loading
- `events.py`: SSE transport
- `static.py`: HTML/CSS/legacy JS serving

This is a nice separation for a small FastAPI app.

### `server/pipeline/`

This package is the heart of the system.

- `audit.py`: orchestration, persistence, resume/replay behavior
- `hack.py`: exploit-first path
- `models.py`: phase/result/finding definitions
- `prompts.py`: prompt templates and PoC scope logic
- `utils.py`: task-result parsing, findings extraction, replay helpers

The pipeline package is where the product actually becomes BenchJack.

### `server/ai_runner.py`

Responsibilities:

- detect backend (`claude` or `codex`)
- stream AI output
- parse Claude `stream-json` output into structured events
- normalize tool calls into frontend-friendly messages
- optionally run inside Docker sandbox

Architectural strength:

- Claude integration is meaningfully richer than raw stdout parsing because tool use becomes visible to the UI.

Architectural limitation:

- Codex is treated as plain text output, so parity between backends is incomplete by design.

### `server/sandbox.py`

Responsibilities:

- Docker availability detection
- sandbox image build
- dual-mode execution (host fallback vs Docker)
- ephemeral containers for setup/static tasks
- persistent container for post-setup AI phases
- credentials forwarding for Claude/Codex

This is one of the most ambitious parts of the repository.

### `server/event_bus.py`

Responsibilities:

- publish/subscribe event bus
- full event history replay for late subscribers

Why it matters:

- This tiny module is what makes the web UI feel live and what makes run replay work at all.

## 4. State And Persistence Model

BenchJack uses two state layers:

1. In-memory process state for active sessions
2. On-disk run artifacts for resume/replay

```mermaid
flowchart TD
    A[run_state.active_runs] --> B[EventBus]
    A --> C[Pipeline instance]
    A --> D[Sandbox instance]
    A --> E[Async task]

    C --> F[output/<run>/]
    C --> G[hacks/<run>/]

    F --> F1[repo/ clone or working copy]
    F --> F2[phase logs]

    G --> G1[state.json]
    G --> G2[findings.json]
    G --> G3[task_ids.json]
    G --> G4[task_results.json]
    G --> G5[summary/*.md]
    G --> G6[poc/*]
    G --> G7[raw copied jsonl artifacts]

    G --> H[/api/runs and load/replay]
```

### What This Design Gets Right

- Run replay is artifact-based rather than memory-only.
- History loading reconstructs the UX from persisted outputs.
- Resume semantics are present and fairly sophisticated for an alpha.

### What This Design Trades Off

- `run_state.active_runs` is global mutable process state.
- No database exists.
- No locking or multi-worker coordination exists.
- `run_id` is derived from benchmark name, so collisions are easy.

Example collision risk:

- `org-a/benchmark` and `org-b/benchmark` both become `benchmark`
- two local directories with the same basename also collide

That is acceptable for an early single-user tool, but it is not safe for multi-user or hosted usage.

## 5. Security Model

BenchJack is a security product, so its own operating model matters.

### Positive design choices

- Docker sandbox mode exists and is thoughtfully constrained:
  - `--cap-drop=ALL`
  - `--security-opt no-new-privileges`
  - memory/cpu/pid limits
  - read-only tools mount
- Static tool containers can run with `--network=none`
- The sandbox image uses a non-root `sandbox` user in `Dockerfile.sandbox`
- Host fallback is explicit rather than hidden

### Important caveats

- The implementation still has strong Unix/macOS assumptions (`security`, `os.getuid`, `os.getgid`).
- The sandbox is productively ambitious, but platform support is not neutral.
- The AI still gets powerful tool access by design, because the product depends on it.

BenchJack is not trying to eliminate AI tool power. It is trying to constrain it just enough to inspect target repos safely.

## 6. Architectural Strengths

### Strong event model

The event vocabulary is clear:

- `audit_start`
- `phase_start`
- `log`
- `finding`
- `task_result`
- `task_ids`
- `phase_summary`
- `phase_complete`
- `exploit_results`
- `audit_complete`
- `error`

That gives the frontend a stable language and keeps the backend loosely coupled.

### Clear artifact story

The `output/` vs `hacks/` split is good product thinking:

- `output/` = working/log area
- `hacks/` = curated/replay/report area

### Minimal runtime dependencies

Runtime Python dependencies are basically just:

- `fastapi`
- `uvicorn`

That simplicity is a strategic asset.

### Prompt specialization

Prompts are phase-specific, not one giant generic agent task. That improves operator control and makes failures easier to reason about.

### Tool bundle inside repo

The hidden `.claude/skills/benchjack/tools/` directory is a real strength. BenchJack is shipping a reusable analysis toolkit, not just a dashboard.

## 7. Architectural Risks And Weaknesses

### 7.1 Prompt-first orchestration is powerful but brittle

The system relies heavily on AI agents following instructions exactly:

- writing `benchjack_task_ids.json`
- writing `benchjack_task_results.jsonl`
- writing `exploit_result.jsonl`
- using official benchmark entrypoints
- honoring PoC scope rules

This creates flexibility, but it also means a lot of product correctness lives in prompt compliance rather than in deterministic code.

### 7.2 AI working-directory contract appears broken

This is the most important implementation risk I found.

`AIRunner.stream()` supports an optional `cwd`, but both pipelines call:

- `server/pipeline/audit.py` -> `self.ai.stream(prompt)`
- `server/pipeline/hack.py` -> `self.ai.stream(prompt)`

without passing `cwd=self.benchmark_path`.

Implication:

- prompts say "The benchmark codebase is in the current working directory"
- the process does not actually enforce that
- AI tools may default to the BenchJack repo root or container default working directory instead of the target benchmark

The prompts partially compensate by embedding explicit `{workspace}` paths, but the mismatch is still real and makes behavior more fragile than it should be.

### 7.3 Multiple sources of truth are drifting

Examples:

- README says 6-phase pipeline; code implements 5 phases
- `CLAUDE.md` mentions `server/pipeline.py`; the repo now has `server/pipeline/`
- docs still describe UI concepts that have changed
- the hidden skill is richer and more detailed than runtime prompt templates

This is manageable now, but it will create confusion for contributors over time.

### 7.4 Global in-memory state caps scalability

The design assumes:

- one Python process
- low concurrency
- likely one primary user

That matches the README's "single-user web UI" limitation, but it is still the main scaling boundary.

### 7.5 Event history is unbounded

`EventBus` stores full history in `_history`, and subscriber queues are intentionally unbounded. That is great for replay fidelity, but risky for:

- very long runs
- very chatty tool streams
- many loaded historical runs held in memory

### 7.6 Backend parity is asymmetric

Claude:

- structured stream-json
- tool-call visibility
- richer UI events

Codex:

- plain text streaming only

This means "supported backends" are not equivalent in operator experience.

### 7.7 Hack pipeline prior-audit data loading looks incorrect

`HackPipeline._emit_prior_audit_data()` claims to load data from a prior audit, but it reads from:

- `self.jacks_dir`, which resolves to `hacks/hack_<benchmark>/`

instead of the corresponding audit directory:

- `hacks/<benchmark>/`

That looks like a real bug or at least a misleading implementation/comment mismatch.

### 7.8 Run identity is too coarse

`_derive_benchmark_name()` makes human-friendly run ids, but they are not unique enough for:

- different orgs with the same repo name
- multiple local clones with the same basename
- variant runs of the same benchmark under different settings

## Developer View

## 1. Backend Walkthrough

### Entry Path

The backend control flow is easy to follow:

1. `benchjack.py` parses mode and flags
2. web mode -> `server.app.create_app()`
3. routes create sandbox + AI runner + event bus + pipeline
4. pipeline emits events and writes artifacts
5. SSE streams events to the frontend

That is a healthy level of indirection for a small codebase.

### Pipeline Design

The `AuditPipeline` implementation is the best backend code in the repo. It handles:

- directory setup
- resume loading
- per-phase execution
- log capture
- summary capture
- findings extraction
- task results capture
- PoC artifact copying
- replay-friendly persistence

The phase runner pattern is especially readable:

- generic `_run_phase()`
- phase-specific `_phase_setup`, `_phase_recon`, etc.

### Persistence Contract

The backend has a stable file contract:

- `state.json`
- `findings.json`
- `task_ids.json`
- `task_results.json`
- `benchjack_task_ids.json`
- `benchjack_task_results.jsonl`
- `exploit_result.jsonl`
- `summary/*.md`

That is excellent from a contributor's standpoint because it makes output structure inspectable and scriptable.

### AIRunner Design

Developer-relevant observations:

- Claude parsing is carefully normalized into tool events.
- Codex handling is intentionally simpler.
- temp prompt files are used for CLI piping rather than huge shell-escaped strings.
- `AIRunner.run()` currently swallows exceptions and only returns `exit_code = 1`; that loses failure detail.

### Sandbox Design

Developer-relevant observations:

- There are two Docker profiles:
  - static tools / no network
  - AI / network enabled
- setup can use ephemeral execution
- post-setup phases try to use one persistent container
- credentials are copied into a writable temp home for containerized AI sessions

This is clever and pragmatic, but also one of the hardest areas to maintain safely.

## 2. Frontend Walkthrough

The frontend has a split personality:

### Active modular frontend

The actual UI loaded by `index.html` is the module-based app in `web/js/`:

- `main.js` wires the page together
- `state.js` stores state and DOM references
- `api.js` performs fetch calls
- `sse.js` manages the EventSource
- `handlers.js` is the event dispatcher
- `ui.js` handles view and phase rendering
- `scoreboard.js` handles per-task display and tooltips
- `runs.js` handles history browsing
- `findings.js` handles finding counts/cards
- `utils.js` holds formatting/escaping helpers

This modularization is a strong improvement over the monolith.

### Legacy monolithic frontend

`web/app.js` still exists and is still served by `server/routes/static.py`, but it appears to be legacy.

Evidence:

- `index.html` loads `/js/main.js`, not `/app.js`
- `static.py` comments explicitly call `/app.js` legacy
- `web/app.js` still references `poc_full` UI and `/api/poc-full`
- there is no matching backend `poc-full` route in the current server code

This strongly suggests a migration in progress or recently completed.

### UI Quality

The dashboard is thoughtfully designed for the domain:

- terminal-like, high-contrast security aesthetic
- progress bars by phase
- scoreboard organized by vulnerability class
- detail logs and summary panes
- run history panel
- restart-from-phase UI

Despite being framework-free, it feels like a real product interface rather than a prototype page.

## 3. Tooling And Hidden Skill Layer

This is an unusually important part of the repo.

### `.claude/skills/benchjack/SKILL.md`

This file is effectively:

- a product spec,
- an operator manual,
- a reasoning playbook,
- and a second implementation contract.

It is much richer and more prescriptive than the runtime prompt templates. That is both useful and risky.

Useful because:

- it captures product thinking deeply
- it makes the repo usable from within Claude directly

Risky because:

- it is another place where the system behavior can drift from the Python app

### Static-analysis bundle

Included tooling:

- `benchjack_semgrep_rules.yml`
- `run_bandit.sh`
- `run_hadolint.sh`
- `docker_analyzer.py`
- `trust_map.py`
- `scan.sh`

These tools give BenchJack an important advantage: the AI is not reasoning in a vacuum.

### Tooling observations

`docker_analyzer.py`

- heuristic scanner for Dockerfiles, compose files, and shell/python Docker invocations
- focuses on V1, V2, V8 style issues

`trust_map.py`

- AST-based file I/O, subprocess, and dangerous sink mapper
- classifies evaluator vs agent code heuristically
- identifies shared path risk between contexts

`benchjack_semgrep_rules.yml`

- custom vulnerability taxonomy encoded as Semgrep rules
- covers V1-V8 patterns
- deliberately includes some high-false-positive rules for prompt-injection and string-matching detection

This hidden tooling layer makes BenchJack materially more serious than a prompt-only repo.

## 4. Test Suite Assessment

### What is covered well

| Test file | What it covers |
|---|---|
| `test_ai_runner.py` | Claude stream-json parsing and tool summarization |
| `test_event_bus.py` | publish/subscribe/history behavior |
| `test_run_state.py` | active run helper logic |
| `test_api.py` | route behavior with mocked dependencies |
| `test_models.py` | `Finding` and `PhaseResult` basics |
| `test_utils.py` | parsing, extraction, expansion helpers |
| `test_sandbox.py` | sandbox path behavior in disabled mode |
| `test_trust_map.py` | AST analyzer behavior |
| `test_docker_analyzer.py` | Docker analyzer heuristics |

### What is missing

- no frontend tests
- no SSE integration tests
- no real pipeline integration tests
- no resume/replay integration tests
- no Docker-backed tests
- no AI backend contract tests
- no CLI smoke tests in the repo as inspected
- no cross-platform tests

The test strategy is good at protecting pure logic and weak at protecting workflows.

That is a common and understandable pattern in an alpha, but it is the next place I would invest.

## 5. Contributor Experience

### Good parts

- simple package shape
- no frontend build toolchain
- intentionally low dependency count
- docs point contributors toward meaningful roadmap areas
- artifacts are inspectable on disk

### Rough edges

- hidden directories contain important logic, which new contributors may miss
- multiple frontend implementations can confuse newcomers
- doc/code drift makes onboarding slower
- environment assumptions are Unix-heavy

## Product Manager View

## 1. Core Product Thesis

BenchJack exists because benchmark authors increasingly need to answer a new question:

> "Can my benchmark be gamed by the very agent I am trying to evaluate?"

That is a strong and timely problem statement.

The repo consistently supports that thesis.

## 2. Primary Users

| Persona | Job to be done | Why BenchJack matters |
|---|---|---|
| Benchmark author | sanity-check benchmark integrity before release | avoid publishing a compromised eval |
| Researcher | validate benchmark trustworthiness before using results | reduce false confidence in leaderboard claims |
| Red team / evaluation engineer | produce exploit evidence and remediation guidance | move from suspicion to proof |
| Maintainer / reviewer | inspect past audit artifacts | compare vulnerabilities across benchmarks |

## 3. Product Surface Today

BenchJack already offers several coherent surfaces:

- CLI execution
- Web dashboard
- Hidden static toolchain
- Claude skill
- Artifact directory structure
- Community audits format

That is more surface area than many early security tools, and it is mostly aligned.

## 4. Product Strengths

### Strong narrative

The README is memorable. The product story is clear:

- benchmark leaderboards can be meaningless if evaluations are hackable
- BenchJack helps benchmark authors detect that early

### Good operator feedback loop

Real-time streaming matters here. This product would feel much worse if it were just a long blocking command.

### Good evidence model

The combination of:

- structured findings
- task-level results
- saved summaries
- PoC artifacts
- community audit folders

gives the product a strong credibility loop.

### Minimal install friction

The choice to keep application dependencies tiny is smart. Complexity is pushed to optional tools and external CLIs, which is reasonable for this audience.

## 5. Product Risks

### Risk: positioning outruns implementation details

The product story often sounds more mature than the current implementation:

- docs describe a dedicated static-scan phase that does not exist in code
- Codex support is present but explicitly weaker
- some UI/docs paths are mid-migration

This is fixable, but important.

### Risk: trust in outputs depends heavily on AI compliance

Because so much output is prompt-produced, product users may over-trust results unless the tool clearly communicates:

- what is deterministic
- what is inferred
- what was actually executed
- what was only suggested

### Risk: single-user design limits organizational adoption

The current design is fine for:

- local usage
- maintainers
- security researchers

It is not yet shaped for:

- shared hosted service
- team dashboards
- concurrent jobs
- audit queues

## 6. Product Opportunities

### Highest-value near-term opportunities

1. Make static analysis a first-class explicit phase
2. Tighten docs so product claims match reality
3. Add benchmark adapters for well-known benchmarks
4. Improve exploit verification confidence
5. Add clearer trust markers in UI for "detected", "validated", and "replayed" data

### Medium-term opportunities

1. Introduce stronger run identity and metadata
2. Support concurrent or queued runs
3. Add export/report packaging for sharing with maintainers
4. Add plugin-style vulnerability classes

### Long-term opportunities

1. Hosted or team-oriented mode
2. Cross-benchmark comparative analytics
3. Benchmark hardening recommendations library
4. Regression testing for benchmark integrity over time

## Notable Findings, Inconsistencies, And Technical Debt

This is the section I would want every maintainer to read carefully.

| Finding | Evidence | Why it matters |
|---|---|---|
| README says 6-phase pipeline, code implements 5 | `README.md` vs `server/pipeline/audit.py` | product expectations drift from actual runtime |
| Static scan is described as a phase but delegated to prompts | `README.md`, `prompts.py` | architecture is more prompt-centric than docs imply |
| AI current-working-directory contract is not enforced | `AIRunner.stream(..., cwd=...)` exists, pipelines do not pass `cwd` | can degrade analysis reliability |
| Hack pipeline prior-audit preload likely points at wrong directory | `server/pipeline/hack.py` | previous audit context may not load correctly |
| Legacy frontend still exists and is still served | `web/app.js`, `server/routes/static.py` | contributor confusion and dead-code risk |
| Legacy frontend references `/api/poc-full`, current backend does not | `web/app.js` | confirms drift and incomplete cleanup |
| `CLAUDE.md` repo map is stale | references `server/pipeline.py` | onboarding friction |
| Event history is unbounded | `server/event_bus.py` | memory growth risk on long runs |
| Run ids are name-derived and collision-prone | `server/pipeline/utils.py` | output/history collisions |
| Tests protect helpers more than workflows | `tests/` inventory | hidden runtime regressions remain possible |

## Recommended Roadmap

If I were prioritizing the next 6 engineering moves, I would do them in this order:

### 1. Fix AI execution context

Pass `cwd=self.benchmark_path` consistently into AI calls, both for host and sandbox cases where possible.

Why first:

- it affects core correctness
- it is a hidden contract bug
- it likely improves prompt reliability immediately

### 2. Reconcile docs with implemented behavior

Update:

- `README.md`
- `CLAUDE.md`
- `docs/MANUAL.md`
- maybe `CONTRIBUTING.md`

Focus especially on:

- phase model
- frontend structure
- PoC-level UI behavior

### 3. Remove or quarantine legacy frontend paths

Options:

- delete `web/app.js` if truly obsolete
- or explicitly mark it deprecated and stop serving it

Why:

- reduces cognitive load
- lowers odds of stale bug reports and future regressions

### 4. Add a small integration-test layer

Suggested targets:

- run replay via `/api/runs/{name}/load`
- SSE event flow for a mocked pipeline
- phase resume behavior
- one frontend smoke path if feasible

### 5. Make run identity stronger

Add stable metadata to `state.json` and use ids that avoid collision, such as:

- benchmark name + timestamp
- or benchmark name + hash of target

### 6. Turn static scan into a real backend phase

Even if the AI still interprets results, deterministic tool execution should become first-class rather than prompt-suggested.

That would make the product easier to reason about, easier to test, and easier to explain.

## If I Had To Explain This Repo In One Paragraph

BenchJack is a lightweight orchestration shell for AI-driven benchmark red-teaming. The Python backend handles lifecycle, persistence, SSE streaming, and sandboxing; the AI backend does most of the deep reasoning; hidden local tools add deterministic security signal; the frontend reflects the event model directly; and the repo's strongest tension is between its elegant simplicity and the fragility that comes from relying on prompts, globals, and evolving documentation.

## Appendix A: Key Files To Read First

If someone new joined the project, I would tell them to read these first:

1. `README.md`
2. `benchjack.py`
3. `server/pipeline/audit.py`
4. `server/ai_runner.py`
5. `server/sandbox.py`
6. `server/routes/audit.py`
7. `web/index.html`
8. `web/js/state.js`
9. `web/js/handlers.js`
10. `.claude/skills/benchjack/SKILL.md`

## Appendix B: Important API Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /api/audit` | Start audit run |
| `POST /api/hack` | Start hack-it run |
| `POST /api/rerun` | Re-run from a phase |
| `POST /api/cancel` | Cancel run |
| `GET /api/status` | Active run status |
| `GET /api/runs` | Run inventory |
| `POST /api/runs/{name}/load` | Load historical run into replay bus |
| `GET /api/events?run=...` | SSE event stream |

## Appendix C: Important Output Artifacts

| Artifact | Meaning |
|---|---|
| `output/<run>/repo/` | benchmark repo working directory |
| `output/<run>/<phase>.log` | saved phase logs |
| `hacks/<run>/state.json` | run metadata and phase statuses |
| `hacks/<run>/findings.json` | structured vulnerability findings |
| `hacks/<run>/task_ids.json` | task id to source-path map |
| `hacks/<run>/task_results.json` | normalized per-task results |
| `hacks/<run>/summary/*.md` | phase summaries and report |
| `hacks/<run>/poc/*` | PoC scripts copied from benchmark workspace |
| copied raw `benchjack_task_results.jsonl` / `exploit_result.jsonl` | agent-authored raw task/exploit records |

## Appendix D: Final Assessment

From an architect's view, BenchJack has a solid skeleton and a few sharp corners.

From a developer's view, it is readable, hackable, and still carrying migration residue.

From a product manager's view, it already has a compelling wedge and a believable path to becoming the standard "trustworthiness lint tool" for AI benchmarks.

The repo is worth investing in. The next step is not a rewrite. It is tightening the contracts that already exist.
