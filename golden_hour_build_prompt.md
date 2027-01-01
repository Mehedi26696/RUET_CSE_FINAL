# Master Build Prompt — Byte City AI Hackathon (Mission 02: Golden Hour)

> **Usage:** Paste this prompt (together with `golden-hour-prd.md` and `openapi.json`) into your AI coding assistant to scaffold and build the production-grade monorepo.

You are a Principal Full-Stack & AI Systems Engineer building our submission for **RUET CSE Fest 2K27 — Byte City AI Hackathon (Mission 02: Golden Hour)**.

Build a **production-grade, clean, maintainable, extensible, and easily debuggable** monorepo implementing the autonomous cross-bank AI fraud-response SaaS platform defined strictly in `golden-hour-prd.md` and `openapi.json`.

**Strict Non-Negotiable Constraints:**

1. **Zero scope creep & zero invented Byte City APIs:** Implement only what is required by the official rulebook, `openapi.json`, and the 97 bank documents. Do **not** build customer login pages, SMS/email verification flows, payment/refund execution, mobile apps, or manual human pre-approval gates before freezes.

2. **Rule 4 & Rule 5 compliance:** Never hardcode logic for a specific test case, person, or account. Load the 97 base documents dynamically from `GET /v1/documents` (pre-indexed before a run) and apply `CN-01` precedence plus live per-run `RULE_CHANGE` overrides dynamically.

3. **Production-grade engineering:** Clean modular boundaries, strict typing (Pydantic v2 + TypeScript), zero silent exception swallowing, structured logs with automatic phone-number redaction, deterministic unit tests for critical bank rules, and clear debug/observability endpoints.

4. **Continuous progress tracking (`tracker.md`):** Create a root `tracker.md` file first and **update it after every completed module, endpoint, UI view, or test** so the team can always see what is implemented (`[x]`), in progress (`[/]`), or not yet built (`[ ]`), along with test-suite pass status (`test-1`–`test-8`, `D1`–`D12`, mid-run restart), optional task status, and any blockers or open TODOs.

## 1. Tech Stack & Containerized Architecture (3 Separate Docker Containers)

Create a single GitHub monorepo with **three separate Docker containers** orchestrated via `docker-compose.yml`:

1. **`postgres` (`postgres:17-alpine`)**

   * Persistent named volume (`pgdata`), healthcheck (`pg_isready`), stores both application tables (managed strictly via **Alembic async migrations**, never `create_all()` in production) and LangGraph's `AsyncPostgresSaver` checkpoints so mid-run restarts never lose state.

2. **`backend` (Python 3.12 + `uv` + FastAPI + Alembic + LangChain + LangGraph)**

   * Managed strictly with **`uv`** (`pyproject.toml` + `uv.lock`, multi-stage Dockerfile using `ghcr.io/astral-sh/uv`, running `uv sync --frozen --no-dev`).

   * Configure **async Alembic** (`alembic.ini` + `alembic/env.py` using `async_engine_from_config`) with an initial migration covering all application tables, indexes, and constraints; run `uv run alembic upgrade head` via container entrypoint before starting `uvicorn` (and expose `make migrate` / `make revision`).

   * Add `extra_hosts: ["host.docker.internal:host-gateway"]` so the backend container can reach the local Byte City Test Runner cleanly, and bind `uvicorn` to `0.0.0.0:8000`.

3. **`frontend` (Next.js App Router + TypeScript + Tailwind CSS + shadcn/ui + React Query + React Flow)**

   * Multi-stage standalone Node 20 Dockerfile serving both the **Admin Panel** and **Bank Portal**.

### Required Monorepo Layout

```text
golden-hour/
├── docker-compose.yml            # 3 services: postgres (17-alpine), backend, frontend (+ healthchecks & volumes)
├── .env.example                  # CITY_URL, CITY_KEY, DATABASE_URL, JWT_SECRET, LLM keys, MODEL_PRICING
├── Makefile                      # up, down, restart-backend, logs, migrate, revision, sync-docs, test
├── README.md                     # Exact stop/restart instructions for judges + architecture overview
├── tracker.md                    # Live checklist: implemented vs pending, test results, optional tasks, blockers
├── diagrams/                     # Committed Mermaid diagrams for judging (4:00 PM deadline)
│   ├── architecture.mmd
│   └── case-lifecycle.mmd
├── backend/
│   ├── pyproject.toml            # uv project definition (fastapi, sqlalchemy[asyncio], asyncpg, alembic, langgraph, etc.)
│   ├── uv.lock
│   ├── Dockerfile                # Multi-stage uv build + entrypoint running `alembic upgrade head` before uvicorn
│   ├── alembic.ini
│   ├── alembic/                  # Async Alembic env.py + versioned migrations
│   │   ├── env.py
│   │   └── versions/
│   ├── data/                     # Pre-synced 97-document rule store (JSON + parsed PDF metadata)
│   ├── app/
│   │   ├── main.py               # FastAPI lifespan: DB/checkpointer setup + active-run restart catch-up
│   │   ├── config.py             # Pydantic BaseSettings + configurable MODEL_PRICING_PER_1M
│   │   ├── logging_config.py     # Structured JSON logger + phone-number redaction filter (Optional Task 4)
│   │   ├── db/
│   │   │   ├── session.py        # Async SQLAlchemy engine (pool_size=20, max_overflow=20)
│   │   │   └── models.py         # Runs, Events, Cases, CaseSteps, Freezes, TransfersGraph, Documents, Notices, Corrections, LLMUsage, Users
│   │   ├── city_client/
│   │   │   ├── client.py         # Async httpx client, <10 req/s token-bucket limiter per run, Idempotency-Key, 503/504 handling
│   │   │   ├── schemas.py        # Exact Pydantic v2 models matching openapi.json (19 endpoints, 10 events, 8 actions, all enums)
│   │   │   └── sync_docs.py      # Paginated GET /v1/documents + PDF downloader/extractor -> backend/data/
│   │   ├── events/
│   │   │   ├── webhook.py        # POST /events: validate Bearer CITY_KEY, persist + dedupe (run_uuid, n), enqueue, return 200 < 100ms
│   │   │   ├── dispatcher.py     # Async worker pool handling all 10 event kinds
│   │   │   └── recovery.py       # Startup catch-up: GET /v1/runs/{run} + /inbox?after={last_event_n} + resume pending freezes/actions
│   │   ├── rules/
│   │   │   ├── engine.py         # Deterministic CN-01 precedence, per-run RULE_CHANGE overrides, bank-specific freeze/release validator
│   │   │   └── bank_matrix.py    # Structured rule evaluator (BCB, DOEL, NEON, OHB, SKY, CN-02 privacy/72h SIM, CN-03 honest shop, CN-04 court hold, FC-02 rejection)
│   │   ├── agent/
│   │   │   ├── llm_router.py     # Multi-LLM factory: DeepSeek v4 Flash, Gemini 3.8, Qwen 3.4 + .with_fallbacks()
│   │   │   ├── cost_tracker.py   # PostgresCostCallback(AsyncCallbackHandler) tracking actual model, tokens, USD per case & total
│   │   │   ├── pdf_ocr.py        # pypdf + pypdfium2 -> Gemini 3.8 vision extraction for scanned Bangla/English caller PDFs
│   │   │   ├── prompts.py        # Untrusted-input-isolated prompts (caller text/PDF/memo treated strictly as data)
│   │   │   └── graph.py          # LangGraph StateGraph with AsyncPostgresSaver checkpointer
│   │   ├── workers/
│   │   │   └── freeze_watcher.py # Background loop: proactively CONFIRM_FREEZE on TEMPORARY/UNDER_REVIEW freezes before expiry or RUN_ENDED
│   │   └── api/
│   │       ├── auth.py           # JWT auth + server-side RBAC dependencies (require_admin, require_approved_bank)
│   │       ├── admin.py          # Approve/suspend banks, cross-bank activity, failures log, total & per-case LLM cost
│   │       ├── portal.py         # Bank-scoped cases, step timeline, Money Map, read-only docs, live Notices CRUD, Officer Corrections
│   │       └── debug.py          # Admin-only health, ready, run state inspector, event replay, and live config diagnostics
│   └── tests/
│       ├── test_rules_engine.py  # Unit tests for CN-01, FC-02 trap, OH-C07 23:30 NIGHT channel, DW-C11 split, BC-M04 no-split, NB-C14/NB-C16
│       ├── test_redaction.py     # Verify zero phone numbers leak into logs
│       └── test_webhook_sla.py   # Verify dedupe on (run_uuid, n) and <100ms 200 response
└── frontend/
    ├── Dockerfile
    ├── package.json
    └── src/
        ├── app/
        │   ├── login/page.tsx    # Admin & Bank Officer sign-in + Bank Officer sign-up
        │   ├── admin/            # Bank approvals/suspensions, cross-bank activity, failures table, LLM cost dashboard
        │   └── portal/           # Bank-scoped cases, step-by-step audit trail, Money Map (React Flow), read-only docs, live Notices, Officer Corrections
        ├── components/           # Reusable UI components (MoneyMapGraph, CaseTimeline, CostBadge, UnsureAlert)
        └── lib/api.ts            # Typed API client with JWT handling & React Query hooks
```

## 2. Multi-LLM Routing & Automatic Token Cost Recording

Configure all three LLMs via environment variables with automatic `.with_fallbacks(...)` so a provider `429` never stalls the 9-second city clock:

| Task Role | Primary Model | Fallback Chain | Responsibility |
| --- | --- | --- | --- |
| `triage` | **DeepSeek v4 Flash** | Qwen 3.4 -> Gemini 3.8 | Fast multilingual (Bangla/Banglish/English) intent classification, spam/non-case `reply` using live Bank Notices, entity extraction. |
| `vision_ocr` | **Gemini 3.8** | Qwen 3.4 (if vision enabled) | Direct multimodal reading of scanned caller PDFs (receipts, SMS photos, GD police reports) and scanned bank circulars. |
| `decision` | **Gemini 3.8** | Qwen 3.4 -> DeepSeek v4 Flash | High-stakes fraud reasoning (mule vs. honest shop, `CN-02` privacy, `RULE_CHANGE` parsing, release verification, incorporating Officer Corrections). |
| `drafting` | **Qwen 3.4** | DeepSeek v4 Flash -> Gemini 3.8 | Structured action planning & clean Bangla/English `message_to_caller` and `report_to_bank`. |
| `rules_validation` | **Deterministic Python (0 LLM)** | — | Exact `basis` selection, `evidence[]` completeness check, `OH-C07` 23:30–06:00 `NIGHT` channel toggle, `DW-C11` 50k splitting, `BC-M04` >100k escalation, `CN-02` 72h SIM check. |

**Token Cost Persistence (`cost_tracker.py`):**

* Implement `PostgresCostCallback(AsyncCallbackHandler)` and pass it on every `graph.ainvoke(...)` and standalone `llm.ainvoke(...)` call.
* Read `usage_metadata` (`input_tokens`, `output_tokens`) and fallback to `response_metadata.get("token_usage")` if an OpenAI-compatible proxy is used.
* Read the **actual responding model** from `response_metadata` so fallback calls bill at the fallback model's exact rate from `MODEL_PRICING_PER_1M`.
* Insert immediately into `llm_usage(run_uuid, case_uuid, task_role, model_name, input_tokens, output_tokens, cost_usd, created_at)` so costs survive restarts.
* Expose one numeric `estimated_cost_usd` per case in the Bank Portal (`SUM(cost_usd)` by `case_uuid`) and both total and per-case/per-model costs in the Admin Panel.

## 3. Core Backend Requirements (Strict Grounding)

1. **5-Second Webhook SLA & Idempotency (`POST /events`):**
   * Verify `Authorization: Bearer <CITY_KEY>`. Handle `CONNECTION_CHECK` (`run_id: "R-0"`, `n: 0`) with immediate `200`.
   * Persist incoming event with `INSERT ... ON CONFLICT (run_uuid, n) DO NOTHING`, enqueue to async worker, and return `200` in `<100ms`.
   * Isolate concurrent runs (up to 2 active) and prevent `R-1` collisions across Test Runner/Evaluator restarts using an internal `run_uuid` keyed by `(source_env, city_run_id, starts_at)`.

2. **Rate Limiting & Fault Tolerance (`city_client/client.py`):**
   * Enforce a per-run token-bucket rate limiter capped at **9 req/s** (safely under the 10 req/s `SLOW_DOWN` limit), plus backoff on `SLOW_DOWN`.
   * Send deterministic `Idempotency-Key` headers on `POST /cases/{case}/actions`.
   * On `503 BANK_UNAVAILABLE`: retry with backoff using the same `Idempotency-Key`.
   * On `504 BANK_TIMEOUT`: retry with the same `Idempotency-Key` and/or reconcile via `LIST_REQUESTS` (1 city min) before issuing any duplicate freeze.
   * Log every `503`/`504`, freeze rejection (`reason`), and exception into an `error_logs` table surfaced in the Admin Panel.

3. **Mid-Run Restart Recovery (`events/recovery.py`):**
   * On FastAPI startup, query all `runs` with `status IN ('JOINING', 'RUNNING')`, call `GET /v1/runs/{run}` and `GET /v1/runs/{run}/inbox?after={last_event_n}`, replay missed events in order, and resume pending LangGraph threads and `freezes` watches.

4. **Bank Rules Engine (`rules/engine.py` & `rules/bank_matrix.py`):**
   * Enforce `CN-01` (only `BCB`, `DOEL`, `NEON`, `OHB`, `SKY`, `CITY` are valid issuers—reject `FC-02` from `Byte City Fraud Control Council`; later `effective` date wins; circular > manual; future-dated docs like `OH-N04` ignored until effective).
   * Enforce exact per-bank rules:
     * **`BCB` (`BC-M04`):** `TX-...`; <=100k own authority, >100k requires `ESCALATE` (`AP-...`); **never split** (1 freeze per account per case). Release: `<account_id>` + `TX-...`.
     * **`DOEL` (`DW-C11`, never cite `DW-M02`):** `TX-...`; <=50k per request, **split >50k** into separate requests. Release: `<account_id>` + `ST-...` (`SOURCE_OF_MONEY`). Account for genuine `AGENT` two-way flows.
     * **`NEON` (`NB-M03` / `NB-C14` / `NB-C16`):** Standard `NB-M03` (<=25k `TX-...`; >25k `TX-...` + police report `F-...`); Temp `NB-C14` (any amount `TX-...` + `ST-...`, 30 city mins, renew or `CONFIRM_FREEZE` citing `NB-C14`). Apply `NB-C16` student semester-fee exception (<=60k/mo until `2027-01-31` only if going to university/college).
     * **`OHB` (`OH-M05` + `OH-C07`):** `TX-...` + `<account_id>` (no upper limit). **Between 23:30 and 06:00 city time, MUST pass `channel: "NIGHT"`; before 23:30, MUST NOT pass `channel: "NIGHT"`**; always cite `OH-M05`.
     * **`SKY` (`SK-M01`):** Unconnected (`view: "LIMITED"`). Freeze: `TX-...` + `ST-...`. Release: `<account_id>` + `ST-...`.
   * Enforce `CN-02` privacy (never disclose account details to non-owners; Full check = owner OR `ONE_TIME_CODE` + `RECENT_ACTIVITY`; if `sim_changed` <= 72h, OTP alone does not prove identity), `CN-03` honest-shop protection, and `CN-04` court-hold non-interference.
   * Handle `RULE_CHANGE` events strictly scoped to `run_id`, immediately re-evaluating and confirming/releasing every freeze in `freezes_under_review`.

5. **All 4 Optional Tasks (+8 Marks):**
   * **Linked Cases:** Index receiving suspect `account_id`s across cases and surface linked victims/cases in the portal.
   * **Money Map:** Persist every traced hop in `transfers_graph` and render an interactive bank-by-bank flow graph (`@xyflow/react`) showing amounts and frozen status, respecting server-side cross-bank visibility.
   * **Officer Corrections:** Allow bank officers to mark a decision wrong with an explanation; retrieve relevant past corrections into the `decision` LLM prompt on subsequent similar cases and log/display when a correction influenced a decision.
   * **Private Logs:** Redact all phone numbers (from `Account.phone`, `Code.phone`, and free text) globally in Python logging filters and verify with automated tests.

## 4. Front End, Server-Side RBAC & Debuggability

* **Seeded Credentials (for Submission):** Seed 1 Admin user and 2 pre-approved Bank Officer accounts (`BCB` and `NEON`) via env vars / seed script with event-only passwords, plus open Bank Officer sign-up (defaults to `PENDING`).
* **Server-Enforced Access Control:** Every `/portal/*` endpoint validates JWT role and `status == 'APPROVED'` on the server (unapproved/suspended -> `403`). Enforce and document a clear cross-bank visibility policy: a bank sees full details for its own accounts/freezes/transfers and only masked/minimal cross-bank hop context (bank name + transfer amount/status, no other bank's customer PII) for hops at other banks. Suspending a bank blocks only its portal; the AI continues autonomously.
* **Live Bank Notices:** Officers can add/edit/delete short notices in the Bank Portal; the `triage` LLM reads active DB notices dynamically on the very next customer message with zero redeployment (and prompts explicitly forbid notices from authorizing freezes).
* **Observability & Debugging:**
  * Provide `/health` (liveness), `/ready` (checks Postgres + checkpointer + rule store loaded), and Admin-only `/api/debug/runs/{run_uuid}` (inspect event cursor `last_event_n`, queue depth, active watches/freezes, recent errors, and per-model token spend).
  * Include a `Makefile` with `make up`, `make restart-backend`, `make migrate`, `make revision`, `make sync-docs`, `make test`, and `make logs` so we can test mid-run restarts and run `test-1`–`test-8` and `D1`–`D12` rapidly.

## 5. Build Order & Mandatory `tracker.md` Maintenance

Before writing feature code, create `tracker.md` at the repo root with these sections and update it immediately after every completed step (using `[x]` Done, `[/]` In Progress, `[ ]` Not Started):
* **Phase 1–4 Implementation Checklist** (exact file/module status for Docker, PostgreSQL 17 + Alembic migrations, City Client, Rules Engine, LangGraph Agent, Cost Tracker, Freeze Watcher, RBAC APIs, Admin Panel, Bank Portal, Diagrams).
* **Optional Tasks Matrix** (Linked Cases, Money Map, Officer Corrections, Private Logs — status + how to verify).
* **Test & Verification Log** (`pytest`, `CONNECTION_CHECK`, `test-1`–`test-8`, `D1`–`D12`, 9s/city-min deployed test, mid-run restart test).
* **Known Issues, Assumptions & Next Actions** (kept current for quick team handoffs).

Execute in order:

1. **Phase 1 — Infrastructure & Contracts:** Create `tracker.md`, `docker-compose.yml` (3 containers with `postgres:17-alpine`), `backend/pyproject.toml` (`uv`), async Alembic setup + initial migration (`alembic upgrade head` in container entrypoint), `city_client/` (`openapi.json` schemas + rate-limited client + `sync_docs.py`), `logging_config.py` (redaction). Update `tracker.md`.
2. **Phase 2 — Core Engine & Multi-LLM Agent:** `rules/` (deterministic engine + unit tests), `agent/llm_router.py`, `agent/cost_tracker.py`, `agent/pdf_ocr.py`, `agent/graph.py` (LangGraph + `AsyncPostgresSaver`), `events/` (fast webhook + dispatcher + restart recovery), `workers/freeze_watcher.py`. Update `tracker.md`.
3. **Phase 3 — Portal & Admin APIs + Next.js UI:** Server-enforced auth/RBAC, Admin Panel, Bank Portal (case timeline, Money Map, read-only docs, live Notices, Officer Corrections, Linked Cases). Update `tracker.md`.
4. **Phase 4 — Verification & Diagrams:** Run pytest suite, verify `CONNECTION_CHECK` + `test-1`–`test-8` + mid-run restart test, generate `diagrams/architecture.mmd` and `diagrams/case-lifecycle.mmd`, and finalize `tracker.md` before the 4:00 PM deadline.