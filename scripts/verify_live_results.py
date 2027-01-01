"""Reconcile completed live runs against authoritative Runner state and saved data."""

import argparse
import asyncio
import json
from pathlib import Path
import time

import httpx

import live_verify as live


async def verify(run_ids):
    output = {"environment": "Local production Docker containers; official Runner; real DeepSeek", "runs": []}
    async with (
        httpx.AsyncClient(
            base_url=live.host_city_url(),
            timeout=20,
            headers={"Authorization": "Bearer " + live.VALUES["CITY_KEY"]},
        ) as city,
        httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=20) as backend,
    ):
        for run_id in run_ids:
            remote = await city.get(f"/v1/runs/{run_id}")
            remote.raise_for_status()
            remote = remote.json()
            if remote["status"] != "ENDED":
                raise RuntimeError(f"{run_id} has not reached its official run end")
            snapshot = await live.snapshot(run_id)
            inbox = await city.get(f"/v1/runs/{run_id}/inbox", params={"after": 0})
            inbox.raise_for_status()
            events = inbox.json()["events"]
            freezes = []
            actions = []
            for freeze_id in sorted({fid for case in remote["cases"] for fid in case["freeze_ids"]}):
                await asyncio.sleep(0.2)
                response = await city.get(f"/v1/runs/{run_id}/freezes/{freeze_id}")
                response.raise_for_status()
                freezes.append(response.json())
            for action_id in sorted({aid for case in remote["cases"] for aid in case["action_ids"]}):
                await asyncio.sleep(0.2)
                response = await city.get(f"/v1/runs/{run_id}/actions/{action_id}")
                response.raise_for_status()
                actions.append(response.json())
            message = next(event for event in events if event["kind"] == "MESSAGE")
            start = time.perf_counter()
            duplicate = await backend.post(
                "/events", json=message, headers={"Authorization": "Bearer " + live.VALUES["CITY_KEY"]}
            )
            latency = round((time.perf_counter() - start) * 1000, 3)
            after_duplicate = await live.snapshot(run_id)
            checks = {
                "official_run_ended": remote["status"] == "ENDED",
                "all_cases_closed": bool(remote["cases"])
                and all(c["closed_at"] and c["outcome"] for c in remote["cases"]),
                "all_cases_report_recovered": bool(remote["cases"])
                and all(c["outcome"] == "RECOVERED" for c in remote["cases"]),
                "all_saved_events_done": all(e["status"] == "DONE" for e in snapshot["events"]),
                "all_actions_resolved": all(a["result"] is not None for a in actions),
                "all_freezes_permanent_active": bool(freezes)
                and all(f["kind"] == "PERMANENT" and f["status"] == "ACTIVE" for f in freezes),
                "real_model_usage_recorded": bool(snapshot["llm_usage"]),
                "no_recorded_errors": not snapshot["errors"],
                "duplicate_webhook_accepted": duplicate.status_code == 200,
                "duplicate_did_not_add_events": len(snapshot["events"]) == len(after_duplicate["events"]),
                "duplicate_did_not_add_actions": len(snapshot["actions"]) == len(after_duplicate["actions"]),
            }
            output["runs"].append(
                {
                    "run_id": run_id,
                    "checks": checks,
                    "all_checks_passed": all(checks.values()),
                    "duplicate_ack_ms": latency,
                    "official_run": remote,
                    "official_freezes": freezes,
                    "official_actions": actions,
                    "application": snapshot,
                }
            )
        ready = await backend.get("/ready")
        output["readiness"] = {"http_status": ready.status_code, "body": ready.json()}
    path = live.ROOT / "reports/live-verification.json"
    path.write_text(
        json.dumps(live.clean(output), ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "report": str(path),
                "runs": [
                    {
                        "run": r["run_id"],
                        "passed": r["all_checks_passed"],
                        "duplicate_ack_ms": r["duplicate_ack_ms"],
                        "official_freezes": r["official_freezes"],
                        "llm_calls": len(r["application"]["llm_usage"]),
                        "estimated_cost_usd": r["application"]["estimated_cost_usd"],
                        "estimated_cost_bdt": r["application"]["estimated_cost_bdt"],
                    }
                    for r in output["runs"]
                ],
            },
            ensure_ascii=True,
        )
    )
    await live.engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", nargs="+")
    asyncio.run(verify(parser.parse_args().runs))
