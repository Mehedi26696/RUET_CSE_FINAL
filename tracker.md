# Golden Hour build tracker

Legend: [x] implemented / locally verified, [/] partial or awaiting scenario verification, [ ] not run.
Updated: 1 January 2027 (Asia/Dhaka). Implementation is not live judge certification.

## Phase 1 - Infrastructure & contracts
- [x] Three separate Docker services: PostgreSQL 17, Python backend, Next.js frontend
- [x] backend/Dockerfile, frontend/Dockerfile: multistage, nonroot, locked dependencies
- [x] backend/.env.example, Makefile, README.md: setup, migrations, sync and judge restart instructions
- [x] backend/pyproject.toml, uv.lock, Python 3.12 pin
- [x] app/db/models.py and session.py: 13 durable application tables, indexes and constraints
- [x] alembic/env.py and versions/e934ff952511_initial.py: async migrations, upgrade before server starts
- [x] app/city_client/schemas.py: generated models for every official OpenAPI schema; all supplied examples validate
- [x] app/city_client/client.py: 9 requests/s per run, bounded retries, stable action keys, error persistence, safe attachment paths
- [x] app/city_client/sync_docs.py: paginated dynamic document/PDF sync, atomic cache and database upserts
- [x] backend/data/: 97 provided documents, 21 PDFs with extracted text; corrupted Bangla repaired in cache, originals preserved
- [x] app/logging_config.py: structured JSON and phone redaction including formatting/exception paths

## Phase 2 - Core engine & agent
- [x] app/rules/engine.py: issuer/effective/replacement precedence, run-scoped changes, identity and city-night boundaries
- [x] app/rules/bank_matrix.py: bank evidence/limits, BCB escalation/no split, Doel split, Neon GD for confirmation, OHB NIGHT and Skyline privacy
- [/] app/rules/policy.py: deterministic English replacement compiler; arbitrary/ambiguous replacement wording blocks visibly
- [x] app/agent/llm_router.py: DeepSeek ONLY for all inference roles, per user instruction
- [x] app/agent/cost_tracker.py: actual response model/tokens, immediate persistence, nullable unknown rates and UI warnings
- [x] app/agent/pdf_ocr.py: text extraction, bounded 3-page batches, DeepSeek vision only when supported/configured
- [x] app/agent/prompts.py and retrieval.py: isolated untrusted input, bounded relevant rule context, relevant correction retrieval
- [x] app/agent/graph.py: checkpointed one-operation plans, collected evidence guard, durable plans before side effects
- [x] Evidence sufficiency / early stop: a specific gap is required for extra evidence; no eager file OCR; act once judgement and bank requirements are supported
- [x] app/agent/identity.py: registered code matching plus corroborated recent transfer activity
- [x] app/events/webhook.py: bearer auth, fast CONNECTION_CHECK, durable dedupe and joining-token generation isolation
- [x] app/events/dispatcher.py: all 10 event kinds, per-run lock, contiguous processed cursor, visible retries/errors
- [x] app/events/recovery.py: inbox catch-up, joining-token generation check, original outbox key reuse
- [x] app/workers/freeze_watcher.py: deterministic confirmation, missing GD collection, renewal near expiry; watches survive closed cases
- [/] Semantic honest-shop/mule decisions, student-fee interpretation, release justification and live replacement changes need real scenario validation

## Phase 3 - APIs & interface
- [x] app/api/auth.py: JWT HttpOnly session, current server RBAC, pending officer signup, environment-controlled seed credentials
- [x] app/api/admin.py: approvals/suspensions, cross-bank activity, failures, total and case/model costs
- [x] app/api/portal.py: bank-visible cases, masked foreign hops, timeline, freezes, linked cases, rule library, notices CRUD, corrections
- [x] app/api/debug.py: redacted config, run cursor/queue/errors/freezes/spend, failed-event replay
- [x] app/main.py and local.py: liveness/readiness, database/checkpoint lifespan, recovery, worker shutdown, Windows-compatible launcher
- [x] Next.js sign-in and officer request view
- [x] Admin overview, investigations, bank access, failures and model usage views
- [x] Bank overview, investigation details, timeline, linked cases, Money Map with frozen status, rules, notices CRUD and corrections views
- [x] Same-origin runtime backend proxy, React Query refresh, server-enforced visibility, responsive styles and shadcn-style button primitive

## Phase 4 - Verification & diagrams
- [x] Deterministic rules, issuer trap, night boundaries, splits, Neon confirmation, release/privacy and redaction tests
- [x] Official contract examples, retry keys and per-run limiter tests
- [x] PostgreSQL webhook dedupe, RBAC masking/suspension, notice CRUD and reused run-generation tests
- [x] Checkpoint interrupted and resumed through a NEW saver/database connection
- [x] Sufficiency regression: verified freeze proceeds with 20 unread PDFs; zero extra file downloads/OCR
- [x] Python lint and compile checks
- [x] Next.js production build and TypeScript checks
- [x] diagrams/architecture.mmd and diagrams/case-lifecycle.mmd
- [x] Final Docker image smoke checks: backend ready, webhook 200, frontend 200, cookie proxy/admin overview

## Optional tasks matrix
| Task | Implementation | Verification |
| --- | --- | --- |
| Linked cases | [x] Shared receiving accounts, same run, bank-filtered IDs | Portal case detail SQL; live scenario pending |
| Money Map | [x] Persisted transfers, React Flow, masked foreign accounts, frozen status | PostgreSQL masking test; browser visual check blocked |
| Officer corrections | [x] Bank-scoped relevant examples, model-reported influence IDs and timeline flag | Code/API implemented; live model influence pending |
| Private logs | [x] Global JSON formatter, raw/masked/Bangla phones | Automated redaction tests passed |

## Test & verification log
- Latest complete pytest: **40 passed in 8.70s** against project PostgreSQL 17 (1 January 2027).
- CONNECTION_CHECK: authenticated 200 under 100ms in local ASGI check; missing key -> 401.
- Durable webhook ACK target: passed on quiet machine. Under concurrent Docker image builds, two runs measured 120ms/217ms; the 100ms target is resource-sensitive. Both remain within the official 5-second SLA.
- Alembic initial upgrade: passed against localhost:55432; no production create_all.
- Backend /ready: 200 with 97 documents and active checkpointer/workers.
- HTTP frontend/login, same-origin cookie proxy and admin overview: passed locally.
- Frontend production build/TypeScript: passed on host and in Node 20 Docker image.
- Python 3.12 uv backend and Node 20 standalone frontend Docker images: final sources built and runtime smoke passed.
- Browser screenshot/interactive review: unavailable because browser access host is unavailable.
- test-1: [ ] not run; test-2: [ ] not run; test-3: [ ] not run; test-4: [ ] not run.
- test-5: [ ] not run; test-6: [ ] not run; test-7: [ ] not run; test-8: [ ] not run.
- D1: [ ] not run; D2: [ ] not run; D3: [ ] not run; D4: [ ] not run.
- D5: [ ] not run; D6: [ ] not run; D7: [ ] not run; D8: [ ] not run.
- D9: [ ] not run; D10: [ ] not run; D11: [ ] not run; D12: [ ] not run.
- Deployed 9s/city-minute test: [ ] no deployment/City credentials supplied.
- Live City mid-run restart: [ ] pending; local checkpoint persistence test passed.

## Known issues, assumptions & next actions
1. Configure backend/.env with City URL/key, DeepSeek key/model, exact pricing, random JWT secret and event passwords. No external credentials were invented.
2. DeepSeek-only is intentional. Official deepseek-flash vision support is verified and configured by default; DEEPSEEK_API_KEY is still needed for live OCR/inference. Custom text-only endpoints must disable vision. Failures are visible.
3. Dynamic rule parser supports explicit English trace/account/statement requirements, limits, approval/GD thresholds and no-split clauses. Unsupported natural language is a visible validation block, not a guessed permission.
4. Run generation isolation uses joining-token hashes plus source/run/start identity. Identical simulated times AND identical joining tokens are indistinguishable in the upstream protocol. Independent Runner installations need distinct SOURCE_ENV values/endpoints.
5. Generated caller messages are deliberately generic to enforce privacy. Rich multilingual account-specific replies and semantic bank scenarios need live validation.
6. Correction influence is model-reported; the UI does not claim independently proven causality.
7. Root is initialized as a local Git repository. No GitHub remote or deployment destination was supplied; nothing has been published.
8. Existing supplied source files are preserved. The app lives directly at repository root.

- DeepSeek vision support verified against official API docs: deepseek-flash accepts image_url/base64 images. Vision now defaults to deepseek-flash; every role remains DeepSeek-only. No paid live inference attempted without a key.
- Container smoke identified a Python patch-version mismatch between builder/runtime uv environments; Dockerfile now shares one exact base image across both stages.

- Final runtime smoke: separate loopback backend:18000/frontend:13000 containers both passed with PostgreSQL 17. Smoke containers are temporary; normal Compose ports remain 8000 and 3000.

- Backend container stop/start reconnected successfully and /ready returned 97 documents. This is a container smoke restart, not a live City mid-run scenario. Temporary smoke containers and development web servers were stopped after verification; database volume remains.

- Configuration relocated to backend/.env; template moved to backend/.env.example. Compose/Make/local loading and README updated. Environment files are excluded from Docker build context and Git.

- Replaced backend/.env password placeholders and JWT secret with cryptographically random strings; DATABASE_URL and running project PostgreSQL role synchronized. Values were not logged.

- Added USD and indicative BDT to admin totals/model usage, bank case costs and debug spend. Configurable USD_TO_BDT=125.25 with 2027-01-01 reference date; USD stays authoritative. Empty pricing maps initialized with published peak estimates, with discounts explicitly excluded. Secrets preserved. Currency validation/precision tests added; verification in progress.

- USD/BDT verification: 40 backend tests passed, including positive/finite FX validation and sub-cent conversion precision. Python lint, Compose configuration and Next.js production/TypeScript build passed. Existing USD storage and secrets preserved.

- Live production test started: real DeepSeek Flash preflight HTTP 200 (44 input + 11 output tokens). Detected authorized Runner at port 12027, corrected CITY_URL from unreachable 8080, and verified 97 documents with configured key. Three-container build and official scenario test in progress.

- First real D1/test-1 runs exposed nested JSON persistence failure: successful lookups were not retained, causing repeated LLM reads and no actions. Stopped only the two owned test runs and preserved raw reports. Fix: explicit Case.set_context with SQLAlchemy flag_modified; regression and fresh live reruns pending.
- Real DeepSeek vision passed on supplied BC-M04 image: own-authority limit 100000, splitting_allowed=false; 769 input + 31 output tokens, 2.962s.

- Persistence regression passed; full suite 41 passed. Production workers/recovery/watchers now filter SOURCE_ENV; integration-test events cannot be consumed by production. Added visible worker exception boundary and safe logging when a run was removed. Fresh live D1 R-3 and test-1 reruns launched at 9s/city-minute after deployment.

- Diagnostic R-4 verified real bank ACCEPTED permanent DOEL freeze of 12000 under DW-C11 and RECOVERED close. Pending action survived an actual backend restart with the same action ID and no duplicate request. R-3/R-4 retained as diagnostic mixed-version runs; stopped owned runs and launched clean final D1/test-1 runs after canonical sufficient-basis selection and clearer evidence feedback.

- Clean D1 R-5 and test-1 R-6 completed naturally and passed authoritative post-run reconciliation: D1 permanent active 20000 (4 LLM calls, $0.0296952 / BDT3.7193); test-1 permanent active 32000 (9 calls, $0.0651462 / BDT8.1596). Duplicate real events added no events/actions. Full remaining 18-scenario matrix launched at 9s/city-minute with two workers; reports/LIVE_TEST_RESULTS.md records actual outputs. Latest suite: 42 passed.

- User requested faster functional checks and retained max two concurrent runs. Queued matrix children will use 3s/city-minute through a parent-process-scoped control file. Active runs keep 9s; D1/test-1 official-speed evidence remains separate. Timing-sensitive failures need 9s reruns.
