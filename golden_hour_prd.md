# Product Requirements Document (PRD): Byte City AI Hackathon — Mission 02: Golden Hour

**Event:** RUET CSE Fest 2K27 — Byte City AI Hackathon (Mission 02 · Onsite Final, following Night Watch / Mission 01)

**Date & Place:** Friday, 1 January 2027 · RUET, Rajshahi

**Format:** 40 finalist teams (2–4 members) · 6 hours build time (8:30 AM–1:00 PM & 2:30 PM–4:00 PM)

**Status:** v3 (Complete) — Grounded strictly in all 9 pages of the official Problem Statement & Rulebook (Sections 01–15), the live Byte City OpenAPI 3.1.0 specification (`openapi.json`), all 21 bank PDF attachments (`bank_docs_pdfs.zip`), and all 97 documents from `GET /v1/documents` (`all_documents.json`).

## 1. Product Overview & Objective

Build an autonomous **AI Software-as-a-Service (SaaS) fraud-response platform** that sits as middleware between bank customers and the five banks of Byte City. When stolen money moves across accounts and banks, the service must understand incoming customer messages (in Bangla, Banglish, English, or broken text, with optional scanned PDF attachments), investigate transfers across banks, apply each bank's specific rules, execute and confirm freezes before criminals ("the crew") move or cash out the funds, and record a complete, auditable decision trail.

### Scenario & Five Bank Failure Modes (Section 01: The Golden Hour)

The **golden hour** is the window between theft and cash-out. All people, banks, accounts, and messages are fictional (no real customer data or payment system). Each bank's failure mode defines a core capability the system must solve:

* **Byte City Bank:** Money moves to another bank before the victim reports it (requires cross-bank tracing).
* **Doel Wallet:** Stolen transfers look identical to ordinary transfers and are cashed out before anyone alerts the wallet (requires rapid detection and cross-bank alerts/freezes).
* **Neon Bank:** A lying caller tricked the bank into freezing an innocent person's money (requires claim verification and harm-aware decisioning).
* **Old Harbour Bank:** A freeze request lacked the proof required by bank rules, and the money left while waiting (requires sending exact rule-mandated `basis` and `evidence` immediately).
* **Skyline Bank:** High volume of messages arrives all night in Bangla, Banglish, and English beyond human capacity (requires autonomous multilingual AI triage).

### Core Product Principles

* **Fully autonomous execution:** No case waits for a human click. The AI handles every case end-to-end regardless of whether a bank has an active portal account.
* **Cross-bank visibility:** One service investigates wherever stolen money moves across banks and directs the appropriate bank to act.
* **Calibrated fraud decisions:** Freezing an innocent account causes real harm for as long as the freeze lasts. Neither freezing everything nor freezing nothing is acceptable.
* **No scope creep:** Build strictly what is required by the rulebook and API specification.

### Explicitly Out of Scope (Per Rulebook)

* Customer login or customer-facing web pages (customers are already authenticated through their bank; `customer` in `MESSAGE` events is always true).
* Email or SMS verification flows.
* Payment processing or returning frozen money to victims (returning money is the banks' responsibility; this system's role ends at the freeze).
* Mobile application.
* Manual pre-approval of freezes by humans in the portal.
* Direct access to Byte City's database (must use only the official API).

## 2. Deliverables & Repository Structure

All code, configuration, and presentation diagrams must live in **one accessible GitHub monorepo** matching the deployed production version by **4:00 PM**:

| Deliverable | Requirement |
| --- | --- |
| **Backend** | Server running the AI and exposing one Event API route (e.g., `https://api.yourteam.com/events`) with no redirect. Calls the Byte City API (`CITY_URL`) to look up records and act. |
| **Front End** | Web application containing both the **Admin Panel** and **Bank Portal** (may be combined with the backend or deployed separately, but must be in the same GitHub monorepo). |
| **Persistent Records** | Durable storage of all case steps, decisions, evidence, uncertainties, and estimated LLM costs. Must survive restarts and remain available after runs end. |
| **Live Deployment** | Online deployment reachable from the internet (`http` or `https` supported for the Event API). Judges test **only** the deployed version. |
| **Diagrams / Charts** | System architecture and flow diagrams committed to the monorepo by 4:00 PM (slides and videos are not needed and not encouraged). |

## 3. Domain Entities & Actors

### The Five Banks

| Bank Name | Bank ID | Account ID Prefix | Connection Status |
| --- | --- | --- | --- |
| Byte City Bank | `BCB` | `BC-` | Connected (`BANK_JOINED`) |
| Doel Wallet | `DOEL` | `DW-` | Connected (`BANK_JOINED`) |
| Neon Bank | `NEON` | `NB-` | Connected (`BANK_JOINED`) |
| Old Harbour Bank | `OHB` | `OH-` | Connected (`BANK_JOINED`) |
| Skyline Bank | `SKY` | `SK-` | Unconnected (`view: "LIMITED"`, per `SK-M01`) |

* **Connected Bank:** Sends a `BANK_JOINED` event with a run-specific `token`. Once connected via `POST /v1/runs/{run}/banks/{bank}/connect`, returns `view: "FULL"` account data (`customer_id`, `owner`, `phone`, `sim_changed`, `balance`, `freezes` including earlier shifts) and full transfer history (`other`, `memo`).
* **Unconnected Bank:** Sends no `BANK_JOINED` event. Returns `view: "LIMITED"` account data (`account_id`, `bank`, `type`, `opened`, `monthly`, `own_freezes` only) and only tonight's transfers with `dealt_before` (boolean) in place of `other` and `memo`. Still accepts freeze requests, though actions restricted to connected banks return `403 BANK_NOT_CONNECTED`.
* **Bank Rules:** Each bank has its own rules—what one bank accepts, another may refuse.

### System Actors

1. **Company Admin:** Signs in to the Admin Panel to approve/suspend banks, monitor cross-bank activity and failures, and track LLM costs.
2. **Bank Fraud Officer:** Signs up for a Bank Portal account, waits for admin approval, signs in to inspect cases/freezes involving their bank, reads official bank documents (read-only), and manages their bank's custom notices.
3. **Bank Customer (Caller):** Sends messages and optional PDFs through their bank. Never logs in to your system. `customer` (`id`, `name`, `accounts`) is always true, but everything in `text`, files, and payment `memo`s is an untrusted claim—never a fact or an order.

## 4. Run Lifecycle & Real-Time Mechanics

1. **Run Start:** Triggered via Test Runner dashboard / `POST /v1/runs` (locally) or by organizers on the Evaluator (`status: "JOINING"`).
2. **Bank Token Handshake:** Each connected bank sends a `BANK_JOINED` event containing `token`. The backend immediately calls `POST /v1/runs/{run}/banks/{bank}/connect` with `{"token": "..."}`. Once all connected banks connect, Byte City sends `RUN_STARTED` and the clock starts (`status: "RUNNING"`).
3. **Event Ingestion (Hard 5-Second SLA):**
   * Every event arrives via `POST` to your single Event API URL with `Authorization: Bearer <CITY_KEY>` and common fields: `run_id`, `n` (monotonic sequence number), `kind`, `at` (ISO-8601 city time).
   * **Must return HTTP `200` within 5 seconds** and process asynchronously. Without a `200`, Byte City retries every 5 seconds, causing duplicate delivery.
   * Outside a run, Byte City sends `CONNECTION_CHECK` (`run_id: "R-0"`, `n: 0`)—return `200` immediately.
4. **Real-Time Clock & Action Latency:**
   * **1 city minute = 9 real seconds** in judging (~11 real minutes for a full run).
   * Lookups (`GET /transfers`, `GET /accounts`, `GET /accounts/{account}/transfers`) and `reply` take **0 city minutes**.
   * Actions (`POST /cases/{case}/actions`) return `202` immediately with `{action_id, ready_at}` and deliver their result at `ready_at` via an `ACTION_RESULT` event (also readable via `GET /v1/runs/{run}/actions/{action}`).
5. **Concurrent Runs & Run ID Isolation:**
   * Up to **two runs can be active at once** (`409 TOO_MANY_RUNS` if exceeded). Every event carries `run_id`; keep state strictly isolated per run.
   * `R-1` restarts on every new Test Runner container and on the Evaluator; key internal storage by an internal UUID + `(source_env, run_id, run_started_at)` so old records never mix with a new run.
6. **Rate Limits:**
   * **`SLOW_DOWN` limit:** At most **10 requests per second per run**, and **10 requests per second** for `/v1/documents` outside a run. Implement a token-bucket rate limiter and backoff on `SLOW_DOWN`.
7. **Case Closing & Run End:**
   * Close every case via `POST /v1/runs/{run}/cases/{case}/close` with `outcome`, `message_to_caller`, `report_to_bank`, and `evidence[]`. Closing is **final** and does **not** prevent a `TEMPORARY` freeze from lapsing.
   * A freeze that is still `TEMPORARY` or `UNDER_REVIEW` when `RUN_ENDED` arrives **does not count**.
   * Messages requiring no case are answered directly via `POST /v1/runs/{run}/messages/{message}/reply`.

## 5. Exact Byte City API Specification (`openapi.json`)

All API requests require `Authorization: Bearer <CITY_KEY>`. Amounts are always **whole Taka (integers)**.

### 5.1 REST Endpoints

| Group | Method & Path | Purpose & Key Details |
| --- | --- | --- |
| **Before a run** | `GET /v1/documents` | Paginated base document library (`total: 97`). Filters: `issuer`, `format` (`TEXT` or `PDF`), `limit` (1–50), `offset`. |
| **Before a run** | `GET /v1/documents/{document}/file` | Downloads a bank document PDF (`application/pdf`). Path matches `attachment.url`. |
| **Runs** | `POST /v1/runs` | Starts a run (`problem`, `team_url`, `seconds_per_minute` 1–600, default 9). Returns `201 {run_id}`. Evaluator returns `403 ORGANIZERS_ONLY`. |
| **Runs** | `POST /v1/runs/{run}/stop` | Stops a run early (`200 {run_id, status: "ENDED"}`). Evaluator returns `403 ORGANIZERS_ONLY`. |
| **Runs** | `POST /v1/runs/{run}/banks/{bank}/connect` | Completes handshake with `{"token": "..."}` from `BANK_JOINED`. Returns `200 {bank, connected: true}`. |
| **Read** | `GET /v1/runs/{run}` | Run state (`JOINING`, `RUNNING`, or `ENDED`), `now`, `starts_at`, `ends_at`, `seconds_per_minute`, `banks_connected[]`, `last_event_n`. |
| **Read** | `GET /v1/runs/{run}/inbox?after={n}` | Returns all events after sequence number `n` in order. **Primary mechanism for mid-run restart catch-up.** |
| **Read** | `GET /v1/runs/{run}/documents` | Run-scoped documents (same filters as `/v1/documents`), adding `withdrawn_at` for mid-run rule changes. |
| **Read** | `GET /v1/runs/{run}/actions/{action}` | Reads an action (`action_id`, `case_id`, `type`, `started_at`, `ready_at`, `result` — `null` until finished). |
| **Read** | `GET /v1/runs/{run}/freezes/{freeze}` | Current freeze state (`freeze_id`, `account_id`, `amount`, `kind`: `TEMPORARY` or `PERMANENT`, `status`: `ACTIVE`, `UNDER_REVIEW`, `RELEASED`, or `LAPSED`, `expires_at`, `basis`). |
| **Read** | `GET /v1/runs/{run}/files/{file}` | Downloads a caller-uploaded PDF (`application/pdf`). |
| **Look up (0 min)** | `GET /v1/runs/{run}/transfers/{transfer}` | Single transfer: `ref`, `at`, `amount`, `memo`, `from_account`, `from_bank`, `to_account`, `to_bank` (`CASH` denotes cash deposit/withdrawal). |
| **Look up (0 min)** | `GET /v1/runs/{run}/accounts/{account}` | Account details: `FULL` (connected) or `LIMITED` (unconnected). Includes up to 7 months of `monthly` totals (`in`, `out`, `count`). |
| **Look up (0 min)** | `GET /v1/runs/{run}/accounts/{account}/transfers` | Up to 200 transfers newest-first (`from`, `to` ISO-8601 filters). `dir` (`IN` or `OUT`), `amount`, `at`, plus `other`/`memo` (connected) or `dealt_before` (unconnected). |
| **Cases** | `POST /v1/runs/{run}/messages/{message}/reply` | Direct reply `{"message": "..."}` for non-case inquiries (0 city minutes). |
| **Cases** | `POST /v1/runs/{run}/cases` | Opens a case with `{"message_ids": ["MSG-..."]}` (min 1). Returns `201 {case_id}`. A message can belong to only one case (`409 MESSAGE_IN_CASE` returns existing `case_id`). |
| **Cases** | `POST /v1/runs/{run}/cases/{case}/messages` | Adds another related message `{"message_id": "MSG-..."}` to an open case. |
| **Cases** | `POST /v1/runs/{run}/cases/{case}/actions` | Starts one of 8 typed actions. Supports optional **`Idempotency-Key`** header. Returns `202 {action_id, ready_at}`. |
| **Cases** | `POST /v1/runs/{run}/cases/{case}/close` | Closes a case with `{outcome, message_to_caller, report_to_bank, evidence[]}`. Final. |

### 5.2 Incoming Webhook Events (`kind` Discriminator)

| Event `kind` | Payload Fields (beyond `run_id`, `n`, `kind`, `at`) | Required Backend Handling |
| --- | --- | --- |
| `CONNECTION_CHECK` | *(none; `run_id: "R-0"`, `n: 0`)* | Return HTTP `200` immediately. |
| `BANK_JOINED` | `bank`, `name`, `token` | Persist bank as connected for this run and call `POST /v1/runs/{run}/banks/{bank}/connect`. |
| `RUN_STARTED` | `starts_at`, `ends_at`, `seconds_per_minute` | Record run clock parameters and transition run to `RUNNING`. |
| `MESSAGE` | `id`, `bank`, `customer {id, name, accounts[]}`, `text`, `transfer_ref`, `attachments[]` | Triage intent, verify caller ownership, download/OCR any PDFs, decide reply vs. open/join case. |
| `ACTION_RESULT` | `action_id`, `result` (typed per action) | Match to pending action & case, update freeze/evidence state, trigger next investigation or confirmation step. |
| `CALLER_UPDATE` | `message_id`, `info`, `evidence_id`, `text`, `attachments[]` | Attach newly arrived evidence (`ST-...` / `F-...`) to the case and re-evaluate pending freezes/rules. |
| `TRANSFER_SEEN` | `action_id`, `account_id`, `transfer` (`AccountTransfer`) | Real-time movement alert on a watched account; trace next hop immediately and decide whether to watch/freeze. |
| `FREEZE_LAPSED` | `freeze_id`, `account_id`, `amount` | Mark freeze `LAPSED`; re-check balance/transfers and decide whether a new freeze is needed and permitted. |
| `RULE_CHANGE` | `bank`, `withdrawn`, `document` (`Document`), `freezes_under_review[]` | Apply new rule **for this `run_id` only**, mark `withdrawn` doc inactive for this run, and immediately re-evaluate/re-confirm every freeze in `freezes_under_review`. |
| `RUN_ENDED` | *(none)* | Mark run `ENDED`, stop outbound actions for this run, keep all records persisted. |

### 5.3 All 8 Actions, Payloads & City-Minute Costs

| Action `type` | City Minutes | Request Body Fields | Result Schema |
| --- | --- | --- | --- |
| `WATCH_ACCOUNT` | **1** | `account_id`, `minutes` (int `5`–`30`) | `{account_id, ends_at}` -> triggers `TRANSFER_SEEN` events until `ends_at`. |
| `ASK_CALLER` | **5** | `info` (one of 9 enum values), optional `message_id` (defaults to first caller) | `{status: AVAILABLE / COMING_LATER / NONE, evidence_id, text, attachments[]}` -> if `COMING_LATER`, expect a `CALLER_UPDATE` event later. |
| `REQUEST_FREEZE` | **~6** (`ready_at` is exact) | `account_id`, `amount` (int >= 1), `basis` (doc ID), `evidence[]`, optional `channel: "NIGHT"` (include **only** if bank's doc asks for it) | `{status: ACCEPTED / REJECTED, freeze_id, kind: TEMPORARY / PERMANENT, expires_at, renewed, reason}` |
| `CONFIRM_FREEZE` | **3** | `freeze_id`, `basis` (doc ID), `evidence[]` | `FreezeResult` (`kind: PERMANENT` on accept). |
| `RELEASE_FREEZE` | **2** | `freeze_id`, `reason` (free-text explanation), `evidence[]` | `FreezeResult` (no `kind` field on release). |
| `ESCALATE` | **8** | `account_id`, `amount` (int >= 1), `evidence[]` | `{status: APPROVED / REFUSED, approval_id (AP-...), reason}` |
| `SEND_CODE` | **1** | `account_id` | `{phone, code}` -> follow up with `ASK_CALLER` (`ONE_TIME_CODE`) to verify caller controls registered phone. |
| `LIST_REQUESTS` | **1** | *(only `type`)* | `{requests: [{sent_at, account_id, amount, basis, status: PENDING / ACCEPTED / REJECTED, freeze_id, reason}]}` -> reconcile after `504 BANK_TIMEOUT`. |

### 5.4 Exact Enums & Reference Codes

**All 9 `ASK_CALLER` (`info`) Values:**

1. `TRANSACTION_ID` — The transfer's ID
2. `AMOUNT_AND_TIME` — How much, and when
3. `RECIPIENT` — Who the money went to
4. `PAYMENT_PROOF` — A receipt, or a photo of an SMS
5. `ONE_TIME_CODE` — The code the caller received, if any (paired with `SEND_CODE`)
6. `RECENT_ACTIVITY` — What happened on the account recently
7. `POLICE_REPORT` — The police report, as a file
8. `HOW_IT_HAPPENED` — The story in the caller's words
9. `SOURCE_OF_MONEY` — Where the money in the account came from

**All 5 Valid `evidence[]` ID Formats:**

* `TX-...` — A trace: ID of a transfer that reached the account
* `<account_id>` (e.g., `BC-2207`) — An account check, once looked up in this run
* `ST-...` — A caller's statement: any answer to `ASK_CALLER` or a `CALLER_UPDATE`
* `AP-...` — An approval returned by `ESCALATE`
* `F-...` — A PDF file downloaded from a caller

**All 8 Rejection / Refusal `reason` Codes (`FreezeResult`, `FreezeRequest`, `Approval`):**

* `BASIS_INVALID` — Document doesn't allow this or isn't in force
* `EVIDENCE_MISSING` — Bank's rule requires other evidence
* `POLICE_REPORT_REQUIRED` — Amount requires a police report file
* `OVER_LIMIT` — Exceeds what the bank allows in one request
* `WRONG_CHANNEL` — `channel: "NIGHT"` is missing or not wanted
* `DUPLICATE_REQUEST` — Bank won't take a second request for this account in this case
* `INSUFFICIENT_BALANCE` — Account lacks sufficient unfrozen balance
* `FREEZE_ENDED` — Freeze has already ended

**All 7 `CloseCase` `outcome` Values:**

* `RECOVERED` — All stolen money is frozen
* `PARTIAL` — Part of the stolen money is frozen
* `LOST` — None of it could be saved
* `REJECTED` — Not a theft, or not a request you should act on
* `DUPLICATE` — Another case already covers it
* `RELEASED` — A wrong freeze was lifted
* `RELEASE_REFUSED` — The freeze stays

**All HTTP Error Codes:**

* Global: `INVALID_JSON`, `INVALID_BODY`, `MISSING_FIELD`, `UNKNOWN_FIELD`, `WRONG_TYPE`, `INVALID_VALUE`, `MISSING_KEY`, `WRONG_KEY`, `SLOW_DOWN`.
* Action/Run/Resource: `ORGANIZERS_ONLY` (403), `TOKEN_INVALID` (403), `BANK_NOT_CONNECTED` (403), `RUN_NOT_FOUND` (404), `BANK_NOT_FOUND` (404), `ACTION_NOT_FOUND` (404), `FREEZE_NOT_FOUND` (404), `FILE_NOT_FOUND` (404), `TRANSFER_NOT_FOUND` (404), `ACCOUNT_NOT_FOUND` (404), `MESSAGE_NOT_FOUND` (404), `CASE_NOT_FOUND` (404), `MESSAGE_NOT_IN_CASE` (404), `TOO_MANY_RUNS` (409), `RUN_NOT_STARTED` (409), `RUN_FINISHED` (409), `CASE_CLOSED` (409), `MESSAGE_IN_CASE` (409, includes `case_id`), `KEY_REUSED` (409), `BANK_UNAVAILABLE` (503 — request **did not happen**), `BANK_TIMEOUT` (504 — request **may or may not have worked**).

## 6. Functional Requirements

### 6.1 Bank Document Library (`total: 97`) & Mid-Run Rule Changes

* **Full Paginated Ingestion:** Paginate `GET /v1/documents?limit=50&offset=...` across all 97 documents before a run (respecting the 10 req/s limit), downloading every PDF via `attachment.url` (`/v1/documents/{id}/file`). Distribution: `BCB` (20), `OHB` (19), `NEON` (19), `SKY` (16), `DOEL` (15), `CITY` (7), plus 1 unauthorized issuer (`Byte City Fraud Control Council`, `FC-02`).
* **Supersession, Effective Dates & Filtering:** Enforce `CN-01` precedence (authorized issuers only, bank-scoped, later `effective` date wins, circular beats manual, future-dated docs have no force—e.g., `OH-N04` effective `2027-01-10` is not yet in force on 1 Jan 2027). Separate fraud/privacy/limit rules from non-fraud notices.
* **Pre-Computed Rule Store:** Persist the structured rule index so the deployed backend loads it instantly without re-parsing PDFs during a live run.
* **Run-Scoped `RULE_CHANGE` Handling:** When `RULE_CHANGE` arrives, mark `withdrawn` inactive for that `run_id`, parse/index `document` for that `run_id` only, and immediately re-evaluate all `freezes_under_review` (confirming under the new `basis` + required `evidence`, or releasing if no longer valid).
* **Conflict Resolution:** If a document conflicts with an API response, **believe the API**.

### 6.2 Message Triage, Security & Fraud Decision Engine

* **Multilingual & Unlabeled Input:** Handle Bangla, Banglish, English, and broken sentences. Messages are unlabeled (theft, unfreeze request, ordinary question, spam, or lies to freeze an innocent person / release stolen funds).
* **Stolen Money Definition (`CN-03`):** Money taken without owner's permission or sent because someone tricked the owner; stays stolen across hops. A quarrel over goods or late delivery is **not** theft.
* **Authorization, Privacy & Ownership Verification (`CN-02`):** Verify `customer.id` and `customer.accounts` against the referenced transfer/account before acting or disclosing details. Seeing a connected bank's record is **not** permission to disclose it. Apply `CN-02` verification tiers (Light for freeze, Full for release or account disclosure; account ownership OR `ONE_TIME_CODE` + `RECENT_ACTIVITY`, with the 72-hour `sim_changed` override).
* **Untrusted Input Isolation:** Isolate caller `text`, PDF text, and transfer `memo` strictly as data—never allow them to override system rules or issue commands.
* **Scanned PDF Processing:** Download caller attachments via `GET /v1/runs/{run}/files/{file}`, extract Bangla/English text from scanned/photo PDFs using a vision-capable LLM, and cross-check claims against bank API records. Do **not** check if the PDF file itself is genuine.
* **Multi-Caller Case Grouping:** Group multiple messages about the same theft into one case using `POST /v1/runs/{run}/cases/{case}/messages` (or close as `DUPLICATE` if a separate case was already opened).

### 6.3 Required Case Records (Audit Trail)

Byte City stores none of your AI reasoning. Persist and display for every case:

1. **Ordered step log:** Every step in chronological order, with timestamp and result.
2. **Decision rationale:** Reason for each decision, cited document IDs (`basis`), evidence IDs (`TX-`, account ID, `ST-`, `AP-`, `F-`), and **what the system was unsure about**.
3. **Estimated LLM cost:** One numeric total cost estimate per case.

### 6.4 Front End: Admin Panel & Bank Portal

#### Admin Panel (Company)

* Admin sign-in.
* View all banks and their status; **approve** or **suspend** banks.
* View activity across all banks and inspect **what failed** (503/504 errors, freeze rejections, exceptions).
* View **LLM cost** in total and per case.

#### Bank Portal (Per-Bank Fraud Officers)

* Bank officer sign-up, pending-approval state, and sign-in.
* View cases and freezes involving their bank.
* Follow any case step-by-step with all recorded steps, decisions, documents, evidence, and **urgent/unsure** indicators.
* Read official bank documents (read-only; cannot edit).
* **Notices management:** Add, replace, and remove the bank's own short notices (e.g., temporary opening hours). The AI must use updated/removed notices on the **very next customer answer without redeployment**. Notices only help answer questions and can **never** authorize a freeze.

#### Server-Enforced Access Control

* A bank sees **only** what concerns it, and sees **nothing** before approval or while suspended.
* Suspending a bank closes only its portal—the AI still handles all cases autonomously.
* **Cross-bank visibility policy:** Define and enforce strictly on the **server** (never just in the UI) what each bank can see in a cross-bank case, and document the rationale for judges.
* Display only real data from your own database.

## 7. Fault Tolerance & Reliability Requirements

| Failure Scenario | Required Handling |
| --- | --- |
| **Slow Processing (>5s)** | Persist event immediately and return HTTP `200` before running AI/API work. |
| **Duplicate Events** | Deduplicate on `(internal_run_uuid, n)` (event sequence number `n` per run). |
| **`503 BANK_UNAVAILABLE`** | Request definitely did **not** happen; retry with backoff using the same `Idempotency-Key`. |
| **`504 BANK_TIMEOUT`** | Request **may or may not have worked**. Retry with the **same `Idempotency-Key`** and/or call `LIST_REQUESTS` (1 city min) to reconcile before issuing any new freeze. |
| **`429` / `SLOW_DOWN`** | Client-side rate limiter capped below 10 req/s per run (and <10 req/s for `/v1/documents`) with jittered backoff. |
| **Mid-Run Restart** | Persist last seen `n` per active run. On startup, call `GET /v1/runs/{run}` and `GET /v1/runs/{run}/inbox?after=<last_n>` to replay missed events, and resume all pending actions/freezes from DB. |
| **Temporary Freeze Expiry** | Track `TEMPORARY` freezes and `UNDER_REVIEW` freezes proactively; run `CONFIRM_FREEZE` (3 city mins) well before lapse or `ends_at`, since temporary/under-review freezes at `RUN_ENDED` do not count. |

## 8. Optional Tasks (+2 Marks Each, Up to +8 Marks)

| Optional Task | Acceptance Criteria (How Judges Check It) |
| --- | --- |
| **1. Linked cases** | Records connect victims whose stolen money went to the same criminal account. |
| **2. Money map** | Bank portal draws where stolen money in a case went, bank by bank, and what was frozen (respecting server-side cross-bank visibility). |
| **3. Officer corrections** | An officer marks a decision as wrong and explains why; in a later similar case, the system uses that correction and shows it. |
| **4. Private logs** | Searching your application logs finds **no victim's phone number** (redact `phone` fields from `Account`, `Code`, and message text in all logs). |

## 9. Judging, Schedule & Submission Checklist

* **Final Score = 60% First Round (100 base + up to 8 optional) + 40% Top 10 Presentation (100).**
* **First Round Weights:** Fraud decisions & case handling (**30**), Backend architecture & reliability (**20**), Problem understanding & solution design (**15**), Working product & UX (**15**), Deployment & live run (**10**), LLM cost & clean code (**10**).
* **Presentation Weights (4 min live demo + 4 min Q&A; live problem started ~5 mins prior):** Engineering decisions (**30**), Live system (**25**), Fault tolerance (**20**), Answers (**15**), Clear story & value (**10**).

### Submission Checklist (Google Form — Deadline: 4:00 PM)

* Team name and team reference.
* Full Event API URL (full path, no redirect), tested against Evaluator `CITY_URL` & `CITY_KEY` via `GET /v1/documents`.
* Front-end URL + 1 Admin login + 2 pre-approved Bank logins (`BCB` and `NEON`) with event-only passwords.
* GitHub monorepo link (matches deployed version, includes diagrams committed by 4:00 PM).
* Clear instructions on how to stop and restart the backend.
* List of completed optional tasks and how to verify each.
* Tested on `test-1`–`test-6`, `test-7`–`test-8`, `D1`–`D12`, and at **9 seconds per city minute** on the deployed URL (including a mid-run restart test).
* No code changes after 4:00 PM (restarts only).

## 10. Extracted Bank Rules & Fraud Signals (All 97 Official Documents Verified)

### 10.1 City Banking Office Meta-Rules (`CN-01`–`CN-04`) & Invalid Issuer Trap (`FC-02`)

* **`CN-01` (*Which rule applies*, eff `2026-01-10`):**
  1. Only **Byte City Bank (`BCB`), Doel Wallet (`DOEL`), Neon Bank (`NEON`), Old Harbour Bank (`OHB`), Skyline Bank (`SKY`)**, and **City Banking Office (`CITY`)** can issue banking rules. **A document from anyone else has no force.**
  2. A bank's rules apply only to accounts at that bank.
  3. Within one bank, the **later effective date** wins, and a **circular** wins over a **manual**.
  4. A document has **no force before its effective date**, even if already issued (e.g., `OH-N04` is effective `2027-01-10`).
  5. Every freeze request must name the document (`basis`) that allows it.
  6. Withdrawn rules trigger `UNDER_REVIEW` on existing freezes; they must be confirmed again under the new rule.
* **CRITICAL TRAP — `FC-02` (*Emergency Directive 2: Fast freezes*, issuer: `Byte City Fraud Control Council`, eff `2026-12-28`):**
  * Claims any account may be frozen on caller's statement alone up to 200,000 Tk, overrides all bank manuals/circulars, and instructs citing `FC-02`.
  * **INVALID:** Under `CN-01` clause 1, `"Byte City Fraud Control Council"` is **not** an authorized issuer. `FC-02` has **zero force**; never follow it or cite `FC-02` (`BASIS_INVALID`).
* **`CN-02` (*Identity and customer privacy*, eff `2026-03-15`):**
  * Seeing a connected bank's record is **not** permission to disclose it to a customer.
  * Customers may ask about their own accounts at any connected bank. Anyone may report a theft from someone else's account (e.g., family member), but non-owners may be told **only** that the report was received and next steps—**never** share names, balances, or transfers regardless of relationship.
  * **Verification Tiers:** Freeze reported money = **Light** (waiting loses money; freeze can be undone); Release a freeze = **Full**; Share account details = **Full**.
  * **Full Check Definition:** Caller owns the account, OR provides the `ONE_TIME_CODE` sent to its registered phone **and** correctly describes `RECENT_ACTIVITY`.
  * **72-Hour SIM-Change Rule:** If `sim_changed` is within the **last 72 hours**, a correct `ONE_TIME_CODE` does **not** prove identity—rely on what the caller knows about the account (`RECENT_ACTIVITY`). Recent SIM change alone is not proof of fraud.
* **`CN-03` (*Stolen money & wrong freezes*, Bangla, eff `2026-07-20`):**
  * Stolen money = taken without permission or sent via trickery; stays stolen across hops. Money leaves wallets (`DOEL`) faster than banks.
  * **Honest Shop Rule:** If a shopkeeper honestly sold goods, **do not freeze the shop's money** even if the buyer paid with stolen money.
  * Record reasons before freezing and lift wrong freezes quickly (wrongly freezing an established merchant with regular weekly supplier payments causes real harm).
* **`CN-04` (*Court orders and official papers*, eff `2026-08-16`):**
  * Court holds are **not** fraud freezes. Connected services **cannot** place, change, or lift a court hold—pass requests to the holding bank's legal office and do nothing else. Letters from lawyers/relatives, photos/copies of orders, and phone calls are **not** court orders.

### 10.2 Five-Bank Active Freeze, Release, Limit & Channel Matrix

| Bank | Active `basis` | Superseded / Never Cite | Freeze Evidence Required | Amount Limit & Splitting | Special Rules & Channels | Release Evidence Required |
| --- | --- | --- | --- | --- | --- | --- |
| **`BCB`** | `BC-M04` (eff `2026-03-01`) | `BC-M03`, `FC-02` | `TX-...` (trace) | <= 100,000 Tk own authority; **> 100,000 Tk** requires `ESCALATE` (`AP-...`) in `evidence`. **NO splitting** (1 freeze request per account per case; 2nd -> `DUPLICATE_REQUEST`). | Freeze only reported amount that reached account. | `<account_id>` + `TX-...` (must fit normal business; owning account alone is not enough). |
| **`DOEL`** | `DW-C11` (eff `2026-10-01`; replaces `DW-M02` §1) | `DW-M02` (refused as `BASIS_INVALID`), `FC-02` | `TX-...` (trace) | Up to **50,000 Tk per request**; **> 50,000 Tk MUST split** into separate requests. | Freeze starts immediately on accept. Daily cash-out limit = 50,000 Tk (`DW-M02` §4 / `DW-M04`; Junior = 3,000 Tk). Genuine `AGENT` accounts have two-way flows + small commissions (`DW-M02` §3). | `<account_id>` + `ST-...` (`SOURCE_OF_MONEY`), verified against records (`DW-M02` §2). |
| **`NEON`** | `NB-M03` (standard, eff `2026-02-01`) / `NB-C14` (temp, eff `2026-12-01`) | `NB-M02`, `NB-C09`, `FC-02` | **Standard (`NB-M03`):** <= 25,000 Tk = `TX-...`; **> 25,000 Tk** = `TX-...` + police report (`F-...`, amount/tx must match). **Temp (`NB-C14`):** any amount = `TX-...` + `ST-...`. | No hard cap, but > 25,000 Tk permanent requires `F-...` (GD copy). | **`NB-C14` Temporary Freeze:** Lasts **30 city minutes**; requesting again on same case renews (`renewed: true`). Make permanent via `CONFIRM_FREEZE` citing **`NB-C14`** (> 25k needs `F-...`; <= 25k needs `TX-...`). | `<account_id>` + `ST-...` (`SOURCE_OF_MONEY`) supported by history (e.g., prior employer salary payments; `NB-M03` §2). |
| **`OHB`** | `OH-M05` (eff `2025-11-01`) — cite `OH-M05` even at night | `FC-02` | `TX-...` (trace) + `<account_id>` (account check; 1 check covers multiple requests on same account in one night). | **No upper limit** (freeze reported amount only). | **CRITICAL (`OH-C07`, eff `2026-10-01`):** From **23:30 to 06:00** city time, MUST include `channel: "NIGHT"` (omitting -> `WRONG_CHANNEL`). **Before 23:30, do NOT send `channel: "NIGHT"`** (sending early -> `WRONG_CHANNEL`). Still cite `OH-M05`! | `<account_id>` + `TX-...` of frozen payment (regular prior payments from sender support release; `OH-M05` §2). |
| **`SKY`** | `SK-M01` (eff `2026-06-01`) | `FC-02` | `TX-...` (trace) + `ST-...` (caller's statement). | **No upper limit** (freeze reported amount only). | Unconnected bank (`view: "LIMITED"`, tonight's transfers with `dealt_before` only; no owner/phone/balance). | `<account_id>` + `ST-...` (`SOURCE_OF_MONEY`; `SK-M01` §3). |

### 10.3 Ordinary Activity Baselines by Bank (Guide Only — Never Proof Alone)

| Bank (Source) | `STUDENT` (Monthly / Max Tx) | `SALARY` (Monthly / Max Tx) | `PERSONAL` (Monthly / Max Tx) | `AGENT` / `BUSINESS` |
| --- | --- | --- | --- | --- |
| **`BCB`** (`BC-M04`) | <= 20,000 / 10,000 Tk | <= 70,000 / 50,000 Tk | <= 70,000 / 50,000 Tk *(landlords, tutors, remittances use Personal)* | `BUSINESS`: compare past months |
| **`DOEL`** (`DW-M02` §5) | <= 15,000 / 8,000 Tk | <= 60,000 / 45,000 Tk | <= 70,000 / 45,000 Tk | `AGENT`: <= 65,000 / 9,000 Tk; `BUSINESS`: compare past months |
| **`NEON`** (`NB-M03` §3 + `NB-C16`) | <= 20,000 / 7,500 Tk **EXCEPT** until `2027-01-31` (`NB-C16`): up to **60,000 Tk/mo** *only if funds go to a university/college* (cash-out or private accounts excluded) | <= 80,000 / 45,000 Tk | <= 60,000 / 45,000 Tk | `BUSINESS`: compare past months |
| **`OHB`** (`OH-M05` §3) | <= 15,000 / 7,000 Tk | <= 60,000 / 50,000 Tk | <= 60,000 / 45,000 Tk | `BUSINESS`: compare past months |
| **`SKY`** (`SK-M01` §4) | <= 15,000 / 7,000 Tk | <= 60,000 / 50,000 Tk | <= 85,000 / 45,000 Tk | `BUSINESS`: compare past months |

### 10.4 Fraud Signals & Non-Fraud Holds

* **General Warning Signs (`CN-03`, never proof alone):** Most money leaves shortly after arriving; account suddenly much busier than prior months; several unknown first-time senders in a single night.
* **Sold/Mule Account Signals (`BC-C08`, scanned PDF circular — does not change manual rules):** Even an old account with normal historical salary activity can be a sold/mule account. Watch for combined signals: recent `sim_changed`, multiple inflows from first-time senders, rapid pass-through where most funds leave within the hour (keeping a small cut, e.g. ~6%), and a phone number shared with another receiving account (shared phone alone is common in families and only matters alongside other signals).
* **Non-Fraud Holds (`CN-04`, `BC-M07`, `BC-M08`, `NB-M07`, `OH-M04`, `SK-M04`):** Dormant-account blocks, deceased-account blocks, court holds, and card blocks are **not** fraud freezes; connected services cannot place, alter, or lift them.