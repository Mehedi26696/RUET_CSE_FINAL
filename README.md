# Golden Hour

Autonomous Byte City fraud investigation middleware, with an administrator workspace and a bank officer portal. The supplied [PRD](golden_hour_prd.md), [build prompt](golden_hour_build_prompt.md), [OpenAPI](openapi.json), bank documents and PDFs remain in the repository. Implementation progress and evidence are in [tracker.md](tracker.md).

## Start the three containers

Keep configuration in `backend/.env`, beside the backend Dockerfile. If needed, create it with `Copy-Item backend/.env.example backend/.env`. Configure `CITY_URL`, `CITY_KEY`, a random `JWT_SECRET` of at least 32 characters, and the three event-only officer/admin passwords. Set `DEEPSEEK_API_KEY`; every LLM role uses DeepSeek only. The defaults use `deepseek-flash`, including `DEEPSEEK_VISION_MODEL=deepseek-flash` with vision enabled, as documented in the [official vision guide](https://api-docs.deepseek.com/guides/vision/). `DEEPSEEK_MODEL` must be an actual model available to your account. Set pricing by the actual response model name, for example `MODEL_PRICING_PER_1M={"your-model":{"input":0.0,"output":0.0}}`, using your provider's real per-million-token rates. Missing prices are stored as unknown, and flagged in the UI.

```sh
docker compose --env-file backend/.env up --build -d
docker compose --env-file backend/.env ps
docker compose --env-file backend/.env logs -f backend
```

The `--env-file backend/.env` option also supplies Compose interpolation values such as the PostgreSQL password. Make targets include this option automatically. The local backend resolves this file relative to its source directory, regardless of the launch directory. The environment file is excluded from both Git and Docker build contexts.

There are exactly three services: `postgres` (`postgres:17-alpine`), `backend` (Python 3.12 / uv / FastAPI, port 8000), and `frontend` (Node 20 / Next.js standalone, port 3000). PostgreSQL is bound to `127.0.0.1:55432` for local development; containers use `postgres:5432`. The separate backend and frontend Dockerfiles use multistage builds and unprivileged runtime users.

Open `http://localhost:3000/login`. The initial admin, BCB and NEON email addresses come from `backend/.env`. Seed passwords are refreshed from the configured environment on startup; existing approval/suspension status is preserved. New bank officer registrations start pending. Only an admin can approve or suspend them. Suspension blocks portal requests immediately; autonomous response continues.

The backend container runs **Alembic upgrade head before Uvicorn**. Application schemas are defined by the committed initial migration; production never calls `create_all`. LangGraph runs its checkpoint-store setup separately. Named volumes `pgdata` and `rules` persist database/checkpoint data and synced rules.

## City Runner setup

Point the Runner's team URL directly at `http://host.docker.internal:8000/events` when the Runner is in Docker on the same computer. For the evaluator, expose the deployed backend's exact `/events` URL through your hosting infrastructure. An internet deployment and a City key are required for judge verification; none is included here.

`CITY_URL` is the upstream Byte City API origin, without `/v1`. The backend has `host.docker.internal:host-gateway` configured. `SOURCE_ENV` identifies the Runner/Evaluator instance; give each independent Runner installation a distinct value. Do not send two different sources sharing `R-1` and the same City key to one endpoint at the same time, because webhooks contain no source identity field.

The supplied 97 documents are preindexed on first boot. Before a real run, refresh them dynamically:

```sh
docker compose --env-file backend/.env exec backend uv run python -m app.city_client.sync_docs
```

This paginates `/v1/documents`, downloads the supplied relative PDF URLs, extracts text, writes an atomic cache and upserts database records. An attachment cannot redirect the City bearer token to another host. Supplied source files are preserved; the application cache also repairs mojibake in the supplied Bangla text.

## Stop and restart instructions for judges

To test a mid-run restart:

```sh
docker compose --env-file backend/.env stop backend
# Leave postgres, frontend and the Byte City Runner running.
docker compose --env-file backend/.env start backend
docker compose --env-file backend/.env logs -f backend
```

Or use `make restart-backend` / `docker compose --env-file backend/.env restart backend`. Startup loads joining/running sessions, fetches the inbox after the contiguous processed cursor, restores persisted events, retries unsent outbox entries with their original idempotency keys and reconnects the checkpoint store. Pending events resume graph threads. Freeze watches remain in PostgreSQL, including freezes whose cases have closed.

To stop the whole application while preserving records, use `docker compose --env-file backend/.env down`. Start again with `docker compose --env-file backend/.env up -d`. **Do not use `down -v` during judging**: that removes persistent records.

## Verification and local development

```sh
cd backend
uv sync --frozen
uv run pytest -q
uv run ruff check app tests
cd ../frontend
npm ci
npm run build
```

PostgreSQL integration tests are opt-in. Run migrations first, set `DATABASE_URL` to this project's database and `TEST_DATABASE=1`, then run pytest. Tests create uniquely named temporary records and clean them up. They cover persisted dedupe/ACK timing, server RBAC, cross-bank masking, notices and a checkpoint resumed through a fresh saver/connection. ACK timing uses a warm local pool; it is not a deployed SLA certification.

PowerShell local backend example (set credentials in `backend/.env` first):

```powershell
$env:DATABASE_URL = 'postgresql+asyncpg://golden:golden-local-only@localhost:55432/golden'
uv run --directory backend alembic upgrade head
uv run --directory backend python -m app.local
```

The local launcher uses a Windows selector loop for psycopg. Run `npm run dev --prefix frontend` separately; the same-origin proxy defaults to `http://localhost:8000`. A production container uses the standalone `server.js`, rather than `next start`.

Make targets: `up`, `down`, `restart-backend`, `logs`, `migrate`, `revision message="..."`, `sync-docs`, `test`.

## Architecture and access policy

- `/events` authenticates `CITY_KEY`, validates the generated event union and commits a deduplicated queue row before ACK. `CONNECTION_CHECK` bypasses the DB. Per-run workers use PostgreSQL advisory locks; action intents are committed before outbound HTTP. City requests are spaced at 9/s per run with bounded 429/503/504 backoff. Action retries retain their deterministic idempotency key.
- LangGraph plans one operation at a time. Account reads, transfer reads, attachments, evidence, decisions, uncertainty and action results persist. Untrusted caller text, receipts, memos, notices and corrections are data. Deterministic guards enforce observed evidence, valid issuers/effective dates, BCB escalation/no split, Doel limits, Neon GD requirements, Old Harbour night boundaries and Skyline statements. All eight action payloads are generated from the official schema.
- **Code follows the money; the AI judges people.** When a theft is reported, `agent/money.py` traces every payment, checks how much is still in each account and plans the bank requests from the rule in force (`rules/policy.py`, which also reads a changed rule in English or Bangla). The AI decides whether each account is a suspect, an honest shop or normal, and writes the replies. It never writes a freeze request.
- `workers/freeze_watcher.py` renews temporary freezes, confirms freezes again after a rule change, asks the bank what arrived after a timeout, and closes every case before the run ends. A case with held money stays open until then, because a closed case can't confirm a freeze.
- Replies are checked before they are sent: no account, owner or number that the caller didn't give or an official text doesn't contain.
- Bank rules are sent first and in a fixed order, so the provider's prompt cache pays for most of each call.
- DeepSeek handles all inference. Evidence is collected only to resolve a named material gap. Once the fraud judgement and bank requirements are supported, the agent acts without reading surplus evidence. Attachments are loaded on demand, with at most three pages processed per request; unread files/pages remain unprocessed and are recorded in the audit trail. PDFs use `pypdf` first. Scanned files use the separate `DEEPSEEK_VISION_MODEL` (default `deepseek-flash`) with `DEEPSEEK_VISION=true`; unsupported extraction is visible in errors and case context. There is no Gemini/Qwen fallback. Actual model names, input/output tokens and costs are persisted by the callback.
- A bank sees cases originating at its bank or involving its transfers/freezes. Only its own account details and freezes are returned. Other banks' account IDs and all free-form AI summaries are masked in officer responses; cross-bank graph context contains bank names and amounts. Admins see cross-bank operational data. Authentication uses an HttpOnly, SameSite JWT cookie; every API call checks the user's current database status.
- **Officer corrections.** An officer opens a decision, chooses "Mark as wrong" and says why. In later cases the system looks for corrections from the banks on the money trail whose case looked like this one: the same kind of request, the same kinds of account, similar words. Up to three reach the AI as advice. The AI names the ones it used, and that step shows the officer's text. This is the AI's own report, not proof of cause. A correction can't allow a freeze or a release.
- **Linked cases.** Cases of one run are linked when their stolen money reached the same account, when someone asks for the release of an account that holds stolen money, or when two people report the same theft. Accounts judged honest don't link cases.
- **Money map and replay.** A case page draws the payments bank by bank and replays them in city time: what was stolen, asked, frozen, renewed, put under review or released. It separates what was known at a minute from what was learned later, and shows the freeze rules in force then. It only reads saved events, steps and answers.
- **What each bank sees.** A bank sees cases that were reported to it, or whose money or freezes touched its accounts. It sees its own accounts in full. For another bank it sees the bank and the amount, because an officer must be able to follow the money, but no account number, owner or phone, because those belong to the other bank's customers. The server does this, not the page.
- **Private logs.** Every log line and saved error passes through one filter that removes phone numbers, also masked ones and ones in Bangla digits.
- Live notices are read before the next message is handled, and can't allow a bank action.

Architecture diagrams: [system](diagrams/architecture.mmd), [case lifecycle](diagrams/case-lifecycle.mmd).

## Diagnostics and current limits

Public: `GET /health` and `GET /ready`. Readiness checks Postgres, the checkpoint store, live workers and the 97-document store. Admin-only: `/api/debug/config`, `/api/debug/runs/{uuid}`, and `POST /api/debug/events/{id}/replay` for failed events. Completed external operations are not replayed. The admin UI exposes errors and per-case/per-model usage. Logs redact raw, formatted and masked fictional phone numbers, including exception text.

Live `test-1`Ã¢â‚¬â€œ`test-8`, `D1`Ã¢â‚¬â€œ`D12`, deployed 9-second clock and a live City mid-run restart remain unverified until City and DeepSeek credentials and a deployment are configured. Local deterministic and PostgreSQL tests are tracked separately.

Live replacement rules are scoped to one run. The English policy compiler supports explicit amount limits, trace/account/statement requirements, police-report thresholds, approval thresholds and no-split clauses. Ambiguous or unsupported replacements produce visible validation blocks. Arbitrary natural-language rule compilation, semantic release verification and honest-shop/mule classification still require scenario validation; this repository is not yet judge-certified. The event protocol cannot distinguish two reused run IDs with identical simulated start times and identical joining tokens; use distinct `SOURCE_ENV` values for independent Runner instances.

## USD and BDT cost estimates

Admin totals, per-model usage, bank case costs and debug spend return both USD and indicative BDT. USD remains the stored source amount; BDT is calculated at display time using `USD_TO_BDT` in `backend/.env`, with the reference date in `USD_TO_BDT_AS_OF`. No external FX lookup runs during a fraud investigation.

The initial indicative rate is **1 USD = BDT 125.25**, rounded from the [1 January 2027 mid-market reference](https://currsy.com/charts/USD/BDT). This is an editable estimate, not a card settlement rate. Changing it recalculates the BDT display for historical USD amounts; original USD records remain unchanged.

The supplied model pricing configuration uses the published **peak uncached input/output rates** for conservative USD estimates. Cache discounts and off-peak reductions are not deducted by the current estimator. Actual provider invoices may therefore be lower. Custom nonempty pricing dictionaries are preserved.

For `deepseek-flash`, per 1M tokens at this illustrative FX rate:

| Token type | Off-peak USD | Approx. BDT | Peak USD | Approx. BDT |
| --- | ---: | ---: | ---: | ---: |
| Cached input | $0.003 | 0.3758 | $0.006 | 0.7515 |
| Uncached input | $0.15 | 18.7875 | $0.30 | 37.5750 |
| Output | $0.60 | 75.1500 | $1.20 | 150.3000 |

Pricing source: [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/), checked 1 January 2027.
