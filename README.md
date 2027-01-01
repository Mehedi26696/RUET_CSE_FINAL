# Apricot — Autonomous Cross-Bank Fraud Response Platform

> **RUET CSE Fest 2K27 · Byte City AI Hackathon — Mission 02: Golden Hour (Onsite Final)**
>
> **Apricot** is an autonomous, multi-bank SaaS fraud-response middleware that sits between customers and the five banks of Byte City. When stolen money hops across accounts and institutions during the *golden hour* before cash-out, Apricot triages multilingual Bangla, Banglish, and English messages (including scanned PDF receipts and police reports), traces multi-hop transfer trails deterministically, enforces every bank's exact regulatory rules, executes and confirms freezes autonomously, and renders a full minute-by-minute auditable replay for bank fraud officers and platform administrators.

---

## Table of Contents

1. [Core Philosophy & Key Capabilities](#1-core-philosophy--key-capabilities)
2. [High-Level System Architecture](#2-high-level-system-architecture)
3. [Case Lifecycle & Fault-Tolerant Pipeline](#3-case-lifecycle--fault-tolerant-pipeline)
4. [Live Product Showcase (Screenshots)](#4-live-product-showcase-screenshots)
5. [Five-Bank Policy & Deterministic Enforcement Matrix](#5-five-bank-policy--deterministic-enforcement-matrix)
6. [Optional Bonus Tasks Verification (+8 Marks)](#6-optional-bonus-tasks-verification-8-marks)
7. [Cross-Bank Access Control & Privacy Policy](#7-cross-bank-access-control--privacy-policy)
8. [Fault Tolerance & Mid-Run Restart Recovery](#8-fault-tolerance--mid-run-restart-recovery)
9. [LLM Cost Efficiency & USD / BDT Accounting](#9-llm-cost-efficiency--usd--bdt-accounting)
10. [Repository Structure & Tech Stack](#10-repository-structure--tech-stack)
11. [Deployment, Local Setup & Judge Restart Runbook](#11-deployment-local-setup--judge-restart-runbook)
12. [Testing, Diagnostics & Honest Limits](#12-testing-diagnostics--honest-limits)

---

## 1. Core Philosophy & Key Capabilities

> **Design Principle: Code follows the money; the AI judges people.**

LLMs excel at understanding unstructured Bangla/Banglish complaints, reading scanned police reports, and distinguishing a money mule from an honest merchant—but LLMs hallucinate exact regulatory limits, forget time-of-day channels, loop on `LIMITED` bank histories, and burn tokens tracing transfers. Apricot separates responsibilities cleanly:

- **Deterministic Money Tracing (`backend/app/agent/money.py` & `casework.py`):** Traces multi-hop splits and commingled funds via deterministic BFS in **0 LLM tokens**, computes surviving unfrozen amounts, summarizes historical vs. tonight activity (`digest()`), and builds exact bank freeze payloads directly from the active rule store (`rules/policy.py`).
- **AI People & Intent Judgment (`backend/app/agent/graph.py`):** DeepSeek Flash classifies intent, judges each account on the trail (`SUSPECT`, `HONEST_SHOP`, `NORMAL`), extracts scanned Bangla/English PDFs on demand, handles ordinary Q&A using official docs + live Bank Portal notices, and explains every decision & uncertainty. **The AI never constructs a raw freeze request directly.**
- **Two-Lock Release Guard (`backend/app/agent/release.py`):** Because releasing stolen money is irreversible, every `RELEASE_FREEZE` must pass two independent locks:
  1. **Deterministic Cross-Case Lock:** Blocks releasing any freeze connected to funds reported stolen tonight across all cases in the run.
  2. **Independent Verifier LLM (`release_check`):** A tool-less second opinion that inspects only the caller's explanation against the actual `sent_by` sender and `earlier_payments_from_this_sender` history.
- **Reply Privacy & Anti-Hallucination Guard (`backend/app/agent/text.py`):** Every outgoing caller message is checked deterministically before sending—blocking leaked foreign account IDs, other customers' names, ungrounded amounts (`>= 1000`), and phone numbers (including Bangla numerals and `lakh`/`hajar` variants).
- **Minute-by-Minute Case Replay & Interactive Money Map (`backend/app/api/replay.py` & `frontend/src/components/replay.tsx`):** Replays every case step-by-step in city time, strictly separating what was known at each minute from what was learned later, alongside active rules, evidence, and freeze states.

---

## 2. High-Level System Architecture

Full Mermaid source: [diagrams/architecture.mmd](diagrams/architecture.mmd)

```mermaid
flowchart LR
    City["Byte City Runner / Evaluator"] -->|"HTTPS POST /events<br/>Bearer CITY_KEY · 10 event kinds"| Caddy["Caddy 2 TLS Proxy<br/>(Hardened Headers · No Redirect)"]
    Caddy -->|"/events · /health · /ready"| Webhook

    subgraph Backend["Apricot Backend · Python 3.12 · FastAPI · uv"]
      Webhook["POST /events<br/>Commit-before-ACK & Dedupe"] --> Queue["Postgres Event Queue<br/>UNIQUE(run_uuid, n)"]
      Queue --> Dispatcher["Per-Run Dispatcher<br/>pg_try_advisory_lock"]
      Dispatcher --> Casework["Deterministic Casework & Money Tracer<br/>agent/money.py · agent/casework.py"]
      Casework --> Graph["LangGraph People Judge<br/>One-Step Checkpointed Loop"]
      Rules["97 Bank Docs · CN-01 Precedence<br/>English & Bangla RULE_CHANGE Compiler"] --> Casework
      Rules -->|"Fixed Prefix (Prompt Cached)"| Graph
      Notices["Live Bank Notices &<br/>Bank-Scoped Officer Corrections"] --> Graph
      Graph --> ReplyGuard["Reply Privacy & Hallucination Guard<br/>agent/text.py"]
      Graph --> ReleaseGuard["Two-Lock Release Guard<br/>agent/release.py"]
      Casework --> PolicyGuard["Deterministic Bank & Evidence Guard<br/>rules/bank_matrix.py · rules/policy.py"]
      ReleaseGuard --> PolicyGuard
      PolicyGuard --> Outbox["Durable Action Outbox<br/>SHA-256 Idempotency-Key"]
      Outbox --> Client["CityClient · 9 req/s/run<br/>Bounded 429/503/504 Retries"]
      Watcher["Freeze Watcher Daemon<br/>20-min Renewal · GD · Re-confirm · Close"] --> PolicyGuard
      Recovery["Startup Crash Recovery<br/>Token Anchor + /inbox?after=n"] --> Queue
      Graph --> DeepSeek["DeepSeek Flash<br/>Text + Scanned PDF Vision OCR"]
      ReleaseGuard --> DeepSeek
      DeepSeek --> Costs["PostgresCostCallback<br/>Cache-Hit & Peak/Off-Peak USD + BDT"]
    end

    Client -->|"Official OpenAPI v1 Endpoints Only"| City

    subgraph Database["PostgreSQL 17 · Persistent External Volume"]
      AppDB["13 Application Tables<br/>Async Alembic Migrations"]
      Checkpoints["LangGraph AsyncPostgresSaver"]
    end

    Graph <--> Checkpoints
    Queue <--> AppDB
    Outbox <--> AppDB
    Costs --> AppDB

    Caddy -->|"All Website & /api/* Traffic"| UI["Apricot Frontend · Next.js 16<br/>Admin & Bank Portal · Replay · Money Map"]
    UI --> Proxy["Same-Origin /api Proxy<br/>HttpOnly SameSite JWT Cookie"]
    Proxy --> RBAC["Server RBAC · Live Status Check<br/>Cross-Bank Masking · api/replay.py"]
    RBAC <--> AppDB
```

---

## 3. Case Lifecycle & Fault-Tolerant Pipeline

Full Mermaid source: [diagrams/case-lifecycle.mmd](diagrams/case-lifecycle.mmd)

```mermaid
flowchart TD
    Event["Webhook Arrives at POST /events"] --> Auth{"Valid CITY_KEY &<br/>OpenAPI Event Union?"}
    Auth -->|No| Reject["401 / 422 Rejected"]
    Auth -->|"CONNECTION_CHECK"| ACK["200 OK (<50ms)"]
    Auth -->|Yes| Persist["Persist Event<br/>UNIQUE(run_uuid, n) + Token Generation"]
    Persist --> ACK
    Persist --> Worker["Per-Run Ordered Dispatcher<br/>(PostgreSQL Advisory Lock)"]
    Worker --> Gather["Deterministic Fact Gathering<br/>agent/casework.py · agent/money.py<br/>Trace Multi-Hop Splits + Account Digests"]
    Gather --> Judge["DeepSeek People Judge<br/>(Static Rules Cached First)<br/>Untrusted Text/PDFs Isolated as Data"]
    Judge -->|"Ordinary Q&A (Live Notice / Docs)"| ReplyCheck["agent/text.py Reply Privacy Guard"]
    ReplyCheck --> Reply["POST /messages/{id}/reply (0 min)"]
    Judge -->|"Release Request"| TwoLock["Two-Lock Release Guard (agent/release.py)<br/>Lock 1: Cross-Case Stolen Check<br/>Lock 2: Independent Verifier LLM"]
    TwoLock -->|Blocked| Refuse["Close: RELEASE_REFUSED"]
    TwoLock -->|Verified| Validate
    Judge -->|"Theft Confirmed (SUSPECT / HONEST_SHOP)"| Protect{"Honest Shop (CN-03) or<br/>Court Hold (CN-04)?"}
    Protect -->|Yes| RejectCase["0 Freezes · Close REJECTED"]
    Protect -->|No| PlanReqs["Deterministic Freeze Planner<br/>BCB Escalate · DOEL 50k Split · OHB NIGHT<br/>NEON NB-M03 / NB-C14 · SKY ST-"]
    PlanReqs --> Validate["CN-01 & Bank Policy Guard"]
    Validate -->|Blocked| Unsure["Persist VALIDATION_BLOCK / Uncertainty"]
    Unsure --> Judge
    Validate --> Outbox["Commit Outbox Row + SHA-256 Key"]
    Outbox --> Send["POST /cases/{id}/actions"]
    Send -->|"503 / 504"| Retry["Retry Same Key / LIST_REQUESTS Reconcile"]
    Retry --> Send
    Send --> Result["ACTION_RESULT / CALLER_UPDATE / TRANSFER_SEEN"]
    Result --> Temp{"TEMPORARY or<br/>UNDER_REVIEW Freeze?"}
    Temp -->|Yes| Watch["Freeze Watcher Daemon<br/>Collect GD · Renew Before 20m · Confirm"]
    Watch --> Validate
    Temp -->|"Permanent & Guarded"| Close["Close Case Before RUN_ENDED<br/>Outcome + Verified Evidence + Safe Reply"]
    RuleChange["Mid-Run RULE_CHANGE"] --> Override["Run-Scoped English/Bangla Rule Override<br/>Mark Freezes UNDER_REVIEW"]
    Override --> Watch
    Restart["Mid-Run Backend Stop / Crash"] --> Recover["Startup Recovery<br/>Verify BANK_JOINED Anchor + /inbox?after=n<br/>Resume Outbox Keys, Watches & Checkpoints"]
    Recover --> Worker
```

---

## 4. Live Product Showcase (Screenshots)

All screenshots below are captured directly from live runs of Apricot against Byte City with real DeepSeek Flash inference and real PostgreSQL persistence.

### Admin Command Center — Cross-Bank Overview, Freezes, Banks & AI Cost

| Cross-Bank Investigations (`Run R-31`, 80% of ৳355,000 Frozen) | All Active, Temporary, Under-Review & Released Freezes |
| :---: | :---: |
| ![Admin Cases Overview](screenshots/cases.png) | ![Cross-Bank Freezes Ledger](screenshots/freeze.png) |

| Bank Portal Governance (Approve / Suspend Independently of AI) | Per-Case & Total DeepSeek Cost Breakdown (`$0.0352` / `৳4.41`) |
| :---: | :---: |
| ![Admin Bank Access Management](screenshots/bank.png) | ![Admin AI Cost Breakdown](screenshots/cost-breakdown.png) |

### Multi-Hop Money Map & Minute-by-Minute Case Replay

| Case K-6 (`RECOVERED` · ৳50,000 Diamond Split `BCB → NEON + DOEL → OHB` · `$0.0023`) | Case K-2 Live (`MONEY HELD` · ৳85,000 Split Across `NEON` & `DOEL` · Bangla Caller Reply) |
| :---: | :---: |
| ![Case K-6 Diamond Split Money Map](screenshots/case-recovered.png) | ![Case K-2 Live Money Held & Bangla Reply](screenshots/case-money_held.png) |

| Case K-2 Final (`RECOVERED` · GD Copy `F-2` Collected, Temp Freeze Renewed & Confirmed · `$0.0028`) | Case K-7 (`RELEASE_REFUSED` · Two-Lock Release Guard Catching Unproven Claim · `$0.0011`) |
| :---: | :---: |
| ![Case K-2 Confirmed Recovery & Evidence](screenshots/case-recovered-1.png) | ![Case K-7 Two-Lock Release Refused](screenshots/case-release_refused.png) |

### Multilingual Customer Q&A & Bank Officer Portal (Cross-Bank Masking + Corrections)

| Ordinary Bangla/Banglish Q&A Answered Directly From Official Circular (`$0.0008`) | BCB Officer Portal — Tenant-Scoped Case Queue (`Run R-32`) |
| :---: | :---: |
| ![Multilingual Q&A Reply](screenshots/case-replied.png) | ![Bank Officer Portal Cases](screenshots/bank-case.png) |

**Bank Officer Case Detail — Server-Side Cross-Bank Masking (`DOEL account 1`) & `"Mark as wrong"` Officer Correction:**

![Bank Officer Masked Money Map & Officer Correction](screenshots/bank-case-lost.png)

---

## 5. Five-Bank Policy & Deterministic Enforcement Matrix

Apricot pre-indexes all **97 official Byte City documents** (including all **21 PDFs**, repairing Bangla mojibake in cache while preserving originals) and enforces **`CN-01` precedence** strictly in code (`backend/app/rules/`):

- **Unauthorized Issuer Defense:** Blocks **`FC-02`** (*Byte City Fraud Control Council*) as `BASIS_INVALID` under `CN-01 §1`.
- **Effective Date Defense:** Ignores future-dated circulars such as **`OH-N04`** (effective `2027-01-10`) until their effective date.
- **Honest Shop & Non-Fraud Hold Protections:** Enforces **`CN-03`** (established merchants' honest sales proceeds are never frozen) and **`CN-04`** (court holds, dormant/deceased/card blocks are never altered or lifted).
- **Dynamic Mid-Run `RULE_CHANGE` Compiler (`rules/policy.py`):** Compiles live English **and Bangla** rule replacements scoped strictly to `run_id`, marks withdrawn rules inactive for that run only, and automatically re-confirms `freezes_under_review[]`.
- **Empirical API-Over-Doc Guard:** `NB-C14` states temporary freezes last 30 city minutes, but empirical runs proved the City ends them after **20 minutes**—so `freeze_watcher.py` renews early before minute 20 (*"If a document says one thing and the API's answer says another, believe the API"*).

| Bank | ID | Prefix | Connection | Active Freeze Basis | Evidence Required | Limit / Splitting / Special Rules |
|---|---|---|---:|---|---|---|
| **Byte City Bank** | `BCB` | `BC-` | Full (`BANK_JOINED`) | `BC-M04` | `TX-...` (+ `AP-...` if `> ৳100k`) | `≤ ৳100k` direct; `> ৳100k` requires `ESCALATE` first; **no splitting** |
| **Doel Wallet** | `DOEL` | `DW-` | Full (`BANK_JOINED`) | `DW-C11` *(never `DW-M02`)* | `TX-...` | Max `৳50,000` per request — **auto-splits** `> ৳50k` into chunks |
| **Neon Bank** | `NEON` | `NB-` | Full (`BANK_JOINED`) | `NB-M03` / `NB-C14` (temp) | `TX-...` (+ `F-...` GD if `> ৳25k`; `NB-C14` temp uses `TX-...` + `ST-...`) | Auto-prefers permanent `NB-M03` when evidence suffices; renews `NB-C14` temp holds before 20m & confirms once GD arrives; respects `NB-C16` student tuition exception |
| **Old Harbour Bank** | `OHB` | `OH-` | Full (`BANK_JOINED`) | `OH-M05` | `TX-...` + `<account_id>` | **`OH-C07` Night Desk:** sends `channel: "NIGHT"` **strictly** during `23:30–05:59` city time |
| **Skyline Bank** | `SKY` | `SK-` | Limited (Unconnected) | `SK-M01` | `TX-...` + `ST-...` | `view: "LIMITED"` (`dealt_before` only); handles missing balance/counterpart safely |

---

## 6. Optional Bonus Tasks Verification (+8 Marks)

All four optional tasks are implemented end-to-end and verifiable directly in the deployed portal and logs:

| Optional Task | Marks | How It Works | How Judges Can Verify |
|---|---:|---|---|
| **1. Linked Cases** | +2 | Links cases within the same run when stolen money reaches a shared suspect account, when someone requests release of an account holding stolen funds, or when multiple callers report the same theft (excluding honest-shop accounts). Filtered by bank visibility. | Open a multi-victim case (e.g., `K-2` / `K-8` in `Cases` with `Linked` badge) to see and click through to linked investigations. |
| **2. Money Map (+ Minute-by-Minute Replay)** | +2 | Persists cross-bank hops in `transfers_graph`, projects bank-by-bank frozen/traced states, masks foreign accounts for officers, and renders an interactive timeline-scrubbable Money Map in [replay.tsx](frontend/src/components/replay.tsx). | Open any fraud case in the Bank Portal or Admin Panel and scrub the city-time slider to inspect hops, amounts, and freeze statuses bank by bank. |
| **3. Officer Corrections** | +2 | Officers click **"Mark as wrong"** on a decision and explain why (`POST /api/portal/cases/{id}/corrections`). Subsequent similar cases retrieve up to 3 relevant corrections from banks on the money trail as advisory context; the AI cites used correction IDs, displaying the officer's note in the timeline (never authorizing freezes/releases). | Sign in as a bank officer, click **Mark as wrong** on a case decision with a reason, then inspect a later similar case's timeline for the applied correction callout. |
| **4. Private Logs** | +2 | Global `PrivateJSONFormatter` + `redact()` ([logging_config.py](backend/app/logging_config.py)) strips raw, `+88`, formatted, masked (`01XXX-220871`), and **Bangla-digit** (`০১৭...`) phone numbers across stdout logs, exception tracebacks, and persisted `error_logs`. | Run `uv run pytest backend/tests/test_redaction.py` or search container logs (`docker compose logs backend`) for any victim phone number → **0 matches**. |

---

## 7. Cross-Bank Access Control & Privacy Policy

All access control is enforced **strictly on the FastAPI server** (`backend/app/api/auth.py`, `portal.py`, `records.py`, `replay.py`, `agent/text.py`), never merely hidden in the UI:

- **Authentication & Live Status Check:** `HttpOnly`, `SameSite=Strict` JWT session cookie forwarded via the Next.js same-origin proxy (`/api/[...path]`, with origin check on mutating requests). Every API call queries the officer's live `users.status` in PostgreSQL—so suspending a bank revokes portal access immediately while autonomous AI investigations continue uninterrupted.
- **Cross-Bank Case Visibility:** A bank officer sees only cases reported at their bank or whose traced transfers/freezes touch their bank. For **their own bank**, officers see full account IDs, balances, freezes, and messages. For **other banks**, officers see only the counterparty **bank name and transferred amount** (e.g., `DOEL account 1`), while foreign account numbers, customer names, and phone numbers are server-masked via `mask_for_bank()`. This enables cross-bank fraud coordination without leaking another bank's customer PII (aligned with data-minimization frameworks like MAS COSMIC).

---

## 8. Fault Tolerance & Mid-Run Restart Recovery

| Failure Mode | Built-In Engineering Mechanism |
|---|---|
| **5-Second Webhook SLA** | `POST /events` validates `CITY_KEY` + Pydantic discriminated union, commits a deduplicated queue row, and returns `200 OK` immediately (typical warm ACK: **5–60 ms** local, **180–460 ms** over public HTTPS). `CONNECTION_CHECK` bypasses DB entirely. |
| **Duplicate Events** | `UNIQUE(run_uuid, n)` + PostgreSQL `ON CONFLICT DO NOTHING`, plus LangGraph thread completion checks so finished nodes never replay side effects. |
| **Reused `R-1` Run IDs & Concurrent Runs** | Up to 2 active runs execute concurrently via per-run PostgreSQL advisory locks (`pg_try_advisory_lock`). Hashing the initial `BANK_JOINED` token into `Run.source_env` isolates fresh `R-1` generations on Runner restarts or Evaluator handoff. |
| **`429 SLOW_DOWN` / `503` / `504`** | Per-run `9 req/s` token-spacing `RateLimiter` stays safely below Byte City's `10 req/s` cap. Bounded exponential backoff retries `429`/`503`/`504` with the **same deterministic SHA-256 `Idempotency-Key`**, and `freeze_watcher.py` uses `LIST_REQUESTS` reconciliation after timeouts. |
| **Mid-Run Stop / Crash & Restart** | On startup, `events/recovery.py` reloads `JOINING`/`RUNNING` runs, verifies the `BANK_JOINED` token anchor, pulls missed events via `GET /v1/runs/{run}/inbox?after={last_event_n}`, resends uncommitted outbox actions with original keys, reconnects `AsyncPostgresSaver` checkpoints, and resumes `freeze_watcher.py`. |

---

## 9. LLM Cost Efficiency & USD / BDT Accounting

- **Prompt-Prefix Caching:** Static official bank rule documents are placed first in a fixed canonical order so DeepSeek's prompt cache absorbs most repeated input tokens.
- **Deterministic Offloading:** Transfer tracing (`money.py`), rule validation (`bank_matrix.py`/`policy.py`), and reply checks (`text.py`) cost **$0 in LLM tokens**.
- **Real Callback Accounting (`cost_tracker.py`):** Captures exact `model_name`, `input_tokens`, `output_tokens`, and `prompt_cache_hit_tokens` (`cache_read`) with UTC peak/off-peak pricing into PostgreSQL (`llm_usage`). Displays authoritative **USD** alongside indicative **BDT** (`1 USD = ৳125.25`, configurable via `USD_TO_BDT` / `USD_TO_BDT_AS_OF` in `backend/.env`).
- **Observed Spend:** Real multi-case runs average **~$0.0008–$0.0028 per case** (`$0.0352` / `৳4.41` total across multiple full runs in [cost-breakdown.png](screenshots/cost-breakdown.png)).

| `deepseek-flash` Token Type (per 1M) | Off-Peak USD | Approx. BDT | Peak USD | Approx. BDT |
|---|---:|---:|---:|---:|
| Cached input | `$0.003` | `৳0.3758` | `$0.006` | `৳0.7515` |
| Uncached input | `$0.150` | `৳18.7875` | `$0.300` | `৳37.5750` |
| Output | `$0.600` | `৳75.1500` | `$1.200` | `৳150.3000` |

---

## 10. Repository Structure & Tech Stack

- **Backend:** Python 3.12 · FastAPI · SQLAlchemy 2 (asyncpg) · Alembic · PostgreSQL 17 · LangGraph (`AsyncPostgresSaver`) · DeepSeek (`deepseek-flash` text + vision OCR via `pypdf` / `pypdfium2`) · `httpx` · `uv`
- **Frontend:** Next.js 16 (standalone) · React 19 · TypeScript · TanStack React Query · Tailwind CSS 4 · Custom SVG Money Map & Minute-by-Minute Replay
- **Deployment:** Docker Compose · Caddy 2 (auto-HTTPS, security headers, zero-redirect `/events` pass-through) · GitHub Actions CI/CD

```text
.
├── backend/
│   ├── app/
│   │   ├── agent/          # graph.py, money.py, casework.py, release.py, text.py, retrieval.py, pdf_ocr.py, cost_tracker.py
│   │   ├── api/            # auth.py, admin.py, portal.py, records.py, replay.py, debug.py
│   │   ├── city_client/    # client.py (9 req/s limiter + retries), schemas.py (OpenAPI generated), sync_docs.py
│   │   ├── db/             # models.py (13 tables), session.py
│   │   ├── events/         # webhook.py, dispatcher.py, recovery.py
│   │   ├── rules/          # engine.py, bank_matrix.py, policy.py (English + Bangla rule compiler)
│   │   └── workers/        # freeze_watcher.py
│   ├── alembic/            # Async database migrations (run before Uvicorn)
│   ├── data/               # 97 pre-indexed bank documents + 21 PDFs
│   └── tests/              # Unit & PostgreSQL integration test suites (pytest)
├── frontend/
│   └── src/
│       ├── app/            # /login, /admin, /portal, /api/[...path] same-origin proxy
│       └── components/     # dashboard.tsx, replay.tsx (Money Map + Replay), money.tsx, brand.tsx
├── deploy/                 # Production Caddyfile, compose.yaml, deploy.sh
├── diagrams/               # architecture.mmd, case-lifecycle.mmd
├── screenshots/            # Live UI screenshots embedded above
├── reports/                # Live run verification reports & matrix outputs
└── scripts/                # live_verify.py, live_matrix.py, verify_live_results.py
```

---

## 11. Deployment, Local Setup & Judge Restart Runbook

### Configuration (`backend/.env`)

Copy `backend/.env.example` to `backend/.env` and set `CITY_URL`, `CITY_KEY`, `SOURCE_ENV`, a 32+ char `JWT_SECRET`, `DEEPSEEK_API_KEY`, and event-only Admin / `BCB` / `NEON` passwords. (`.env` files are excluded from Git and Docker build contexts.)

### Start Locally with Docker Compose

```sh
docker compose --env-file backend/.env up --build -d
docker compose --env-file backend/.env ps
docker compose --env-file backend/.env logs -f backend
```

Refresh the 97-document library dynamically against `CITY_URL` before a run:

```sh
docker compose --env-file backend/.env exec backend uv run python -m app.city_client.sync_docs
```

### Stop & Restart Instructions for Judges

**Production Server (`/opt/bytecity`, per [deploy/compose.yaml](deploy/compose.yaml)):**

```sh
# Stop only the backend mid-run (PostgreSQL, frontend, and Caddy stay online)
docker compose -f /opt/bytecity/compose.yaml stop backend

# Start the backend again (automatically runs recovery.py inbox catch-up)
docker compose -f /opt/bytecity/compose.yaml start backend
docker compose -f /opt/bytecity/compose.yaml logs -f backend
```

**Local Docker Compose:**

```sh
docker compose --env-file backend/.env stop backend
docker compose --env-file backend/.env start backend
# Or: make restart-backend
```

> **Note:** Never run `docker compose down -v` during judging—use `stop`/`start` or `down`/`up -d` so PostgreSQL volumes stay intact.

### Local Development Without Docker (PowerShell)

```powershell
$env:DATABASE_URL = 'postgresql+asyncpg://golden:golden-local-only@localhost:55432/golden'
uv run --directory backend alembic upgrade head
uv run --directory backend python -m app.local
# In a second terminal:
npm run dev --prefix frontend
```

---

## 12. Testing, Diagnostics & Honest Limits

### Running Automated Tests

```sh
cd backend
uv sync --frozen
uv run pytest -q
uv run ruff check app tests

# Opt-in PostgreSQL integration tests (dedupe, RBAC masking, notices, fresh-connection checkpoint resume):
# TEST_DATABASE=1 DATABASE_URL=postgresql+asyncpg://golden:golden-local-only@localhost:55432/golden uv run pytest -q

cd ../frontend
npm ci
npm run build
```

### Diagnostics Endpoints
- **Public:** `GET /health` (`{"status":"alive"}`) and `GET /ready` (verifies PostgreSQL, LangGraph checkpointer, live workers, and `>= 97` pre-indexed documents).
- **Admin-Only:** `GET /api/debug/config`, `GET /api/debug/runs/{run_uuid}`, and `POST /api/debug/events/{event_id}/replay` (safely replays `FAILED` events without re-running completed operations).

### Honest Design Limits
- **Arbitrary Mid-Run Rule Wording:** `rules/policy.py` compiles explicit English and Bangla clauses (limits, trace/account/statement requirements, GD/approval thresholds, no-split clauses). Ambiguous or novel policy clauses fail safe as visible validation blocks rather than guessing banking authority.
- **Reused Run IDs with Identical Tokens:** Independent Runner installations should use distinct `SOURCE_ENV` values so `R-1` sessions never collide if simulated timestamps and joining tokens were identical.
- **Correction Causality:** Officer correction influence is reported by the AI and displayed transparently in the case timeline as advisory context—it is never treated as legal authority for a freeze or release.
