# Live service test evidence

These files contain actual requests, model outputs, usage and results from the local production Docker deployment, the official Byte City Runner and the real DeepSeek API. They are not mock outputs or unit-test fixtures.

## Test conditions

- Three production services: FastAPI backend, Next.js frontend and PostgreSQL 17.
- Byte City Runner: the already-running `naim145/byte-city-test-runner` container, exposed at port 12027.
- Official scenarios use 9 real seconds per city minute.
- DeepSeek text and vision use `deepseek-flash` with the configured key.
- Reports remove service credentials, bank joining tokens, codes and phone numbers.
- USD values are peak-rate estimates calculated from actual returned token counts. Cache/off-peak discounts are not deducted. BDT is indicative at the configured 125.25 rate.

## Evidence files

- `live-*/report.json`: chronological scenario snapshots, final official inbox, saved decisions, action requests/results, freezes and model/token usage.
- `live-vision-*.json`: real vision extraction from the supplied BC-M04 first-page image.
- `live-portal-*.json`: real frontend proxy/session/RBAC checks.
- `live-verification.json`: authoritative post-run reconciliation, generated only after the requested runs end naturally.

R-1/R-2 are stopped diagnostic runs that exposed nested JSON persistence failure. R-3/R-4 are diagnostic runs after that fix; they exposed insufficient feedback around missing statement evidence. R-4 also demonstrated a real accepted Doel freeze and recovery through a backend restart. These reports are retained and are not presented as clean final passes.

The final clean runs are R-5 (D1) and R-6 (test-1). Their pending run-end verification will be recorded in `LIVE_TEST_RESULTS.md`.

## Reproduce

Configure `backend/.env`, run `make up`, and then:

```sh
make live-test problem=D1
make live-test problem=test-1 restart_after=150
make live-report runs="R-5 R-6"
```

The Runner allocates new run IDs on each invocation. Use the IDs printed by your run in the final command. Up to two scenarios may run concurrently. Each invocation makes real billed model calls. No new account credentials or payment plans are created by the scripts.
