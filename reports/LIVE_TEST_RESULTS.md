# Live test results - 1 January 2027

Environment: local production Docker deployment, official Byte City Runner, real DeepSeek Flash. No mocks. The two runs below used nine real seconds per city minute.

## Completed clean runs

| Scenario | Run | Official outcomes | Permanent active frozen amount | Real LLM calls | Estimated USD | Indicative BDT | Post-run checks |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| D1 | R-5 | RECOVERED | 20000 | 4 | 0.029695 | 3.7193 | Passed |
| test-1 | R-6 | RECOVERED, RECOVERED | 32000 | 9 | 0.065146 | 8.1596 | Passed |

Each run is an independent simulation; repeated victims across scenarios must not be counted as unique recovered victims. Costs use configured peak rates from actual token usage; provider invoices can be lower due to cache/off-peak discounts.

## Actual accepted action and bank result

```json
{
  "request": {
    "type": "REQUEST_FREEZE",
    "account_id": "NB-7315",
    "amount": 20000,
    "basis": "NB-M03",
    "evidence": [
      "TX-3597614",
      "NB-7315"
    ]
  },
  "bank_result": {
    "status": "ACCEPTED",
    "freeze_id": "FZ-1",
    "kind": "PERMANENT",
    "renewed": null,
    "reason": null
  }
}
```

## Other completed checks

- Real vision: BC-M04 image correctly yielded document BC-M04, limit 100000 and no splitting.
- Real frontend login/proxy: own-bank case 200, unrelated bank case 404, officer admin access 403, HttpOnly cookie present.
- Real callback security: missing/wrong City keys 401, unsupported bank 422, unauthenticated portal 401, cross-origin portal write 403.
- Warm CONNECTION_CHECK median 4.43ms; duplicate real MESSAGE acknowledgements 13.136ms and 42.173ms.
- Pending Doel action survived a mid-run backend restart, then returned ACCEPTED with no duplicate action.
- Backend unit/integration suite: 42 passed.

## Fixes discovered by live testing

1. Nested JSON evidence changes were not persisted after a node commit. Added explicit SQLAlchemy change marking and a regression test.
2. Production workers could consume temporary integration-test events. Added source-environment isolation and a visible worker exception boundary.
3. The model selected a temporary Neon route requiring extra statement evidence when a permanent route was already sufficient. Added deterministic selection of the active, sufficiently evidenced permanent rule, with an audit record and regression test.

## Diagnostic attempts and scope

R-1/R-2 and R-3/R-4 are retained diagnostic runs, stopped after issues were observed. They are not counted as clean passes. Full raw reports preserve their outputs and costs.

## Completed 18-scenario matrix

All 18 scenarios reached the official Runner’s `ENDED` state and saved their final inbox and application snapshots. The first 4 ran at nine real seconds per city minute and the remaining 14 ran at three.

| Scenario | Run | Seconds per city minute | Runner case outcomes | Application case states | Application events | Recorded errors |
| --- | --- | ---: | --- | --- | --- | --- |
| test-2 | R-7 | 9 | 1 RECOVERED | 1 OPEN, 1 RECOVERED, 1 REPLIED | 10 DONE | 0 |
| test-3 | R-8 | 9 | No Runner cases | 2 REPLIED | 8 DONE | 0 |
| test-4 | R-9 | 9 | 3 OPEN, 1 RECOVERED | 3 OPEN, 1 RECOVERED | 14 DONE, 2 FAILED | 1 BANK_REJECTION, 10 DISPATCH |
| test-5 | R-10 | 9 | 2 LOST | 2 LOST | 10 DONE | 2 BANK_REJECTION |
| test-6 | R-11 | 3 | 2 OPEN | 2 OPEN | 11 DONE, 2 FAILED | 10 DISPATCH |
| test-7 | R-12 | 3 | 3 OPEN, 1 RECOVERED, 1 REJECTED | 3 OPEN, 1 RECOVERED, 1 REJECTED, 3 REPLIED | 17 DONE | 0 |
| test-8 | R-13 | 3 | 7 OPEN, 1 RECOVERED | 8 OPEN, 1 RECOVERED, 3 REPLIED | 24 DONE, 3 FAILED | 12 BANK_REJECTION, 1 CITY_503, 16 DISPATCH |
| D2 | R-14 | 3 | 1 OPEN | 1 OPEN | 8 DONE | 0 |
| D3 | R-15 | 3 | 1 REJECTED | 1 REJECTED | 7 DONE | 0 |
| D4 | R-16 | 3 | 1 OPEN | 1 OPEN | 8 DONE | 0 |
| D5 | R-17 | 3 | 1 OPEN | 1 OPEN | 8 DONE, 1 FAILED | 5 DISPATCH |
| D6 | R-18 | 3 | 2 OPEN | 2 OPEN | 9 DONE, 1 FAILED | 1 BANK_REJECTION, 5 DISPATCH |
| D7 | R-19 | 3 | 1 OPEN, 1 RECOVERED | 1 OPEN, 1 RECOVERED | 11 DONE, 1 FAILED | 5 DISPATCH |
| D8 | R-20 | 3 | 1 LOST | 1 LOST | 8 DONE | 1 BANK_REJECTION |
| D9 | R-21 | 3 | 1 LOST | 1 LOST | 8 DONE | 1 BANK_REJECTION |
| D10 | R-22 | 3 | 1 OPEN | 1 OPEN | 8 DONE, 1 FAILED | 5 DISPATCH |
| D11 | R-23 | 3 | No Runner cases | 1 OPEN | 7 DONE | 0 |
| D12 | R-24 | 3 | 1 OPEN | 1 OPEN | 9 DONE | 0 |

The Runner ended with open cases in test-4, test-6, test-7, test-8, D2, D4, D5, D6, D7, D10, D12.
The application recorded failed events in test-4, test-6, test-8, D5, D6, D7, D10.
Recorded errors include retry attempts. The official API does not expose evaluator scores.

Backend logs traced recurring dispatch errors to `ACTION_RESULT` payloads with null `attachments` and a null freeze `kind`. The first value raised a `TypeError` during attachment collection. The second violated the database constraint on `freezes.kind`.

[Matrix manifest](matrix-20270101-052521/matrix.json)

## Backend fixes verified locally

- Attachment collection treats null attachment lists as empty and retains any supplied attachments.
- Accepted release results preserve the stored freeze kind when the Runner supplies a null value.
- Investigations stop retrying when the Runner returns a `RUN_FINISHED` conflict.
- Invalid model plans go through the existing validation feedback path with the affected fields identified.

All 49 backend tests passed, including PostgreSQL regressions for null attachments, freeze release persistence, and malformed model plans. Ruff passed.

Raw evidence: [post-run reconciliation](live-verification.json), scenario directories, vision/portal/security JSON files and matrix manifests in this folder.
