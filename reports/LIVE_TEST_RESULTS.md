# Live test results - 1 January 2027

Environment: local production Docker deployment, official Byte City Runner, real DeepSeek Flash. No mocks. Clock: 9 real seconds per city minute.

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

The remaining 18 official scenarios are now running as a two-worker matrix. Outcomes will be appended after completion. These checks establish observed behavior; no hidden evaluator score is available through the supplied official API.

Raw evidence: [post-run reconciliation](live-verification.json), scenario directories, vision/portal/security JSON files and matrix manifests in this folder.
