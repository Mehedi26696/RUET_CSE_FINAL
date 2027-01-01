"""Run the remaining official scenarios with two concurrent real services tests."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


async def main(args):
    directory = ROOT / "reports" / datetime.now(timezone.utc).strftime("matrix-%Y%m%d-%H%M%S")
    directory.mkdir(parents=True)
    manifest = {
        "seconds_per_minute": args.seconds_per_minute,
        "concurrency": args.concurrency,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "status": "RUNNING",
        "scenarios": [{"problem": problem, "status": "QUEUED"} for problem in args.problems],
    }
    manifest_path = directory / "matrix.json"

    def save():
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    save()
    print(
        json.dumps(
            {"matrix": str(manifest_path), "scenarios": len(args.problems), "clock": args.seconds_per_minute}
        ),
        flush=True,
    )
    semaphore = asyncio.Semaphore(args.concurrency)

    async def scenario(record):
        async with semaphore:
            record["status"] = "RUNNING"
            record["started_at"] = datetime.now(timezone.utc).isoformat()
            save()
            log_path = directory / (record["problem"] + ".log")
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                str(ROOT / "scripts/live_verify.py"),
                "--problem",
                record["problem"],
                "--seconds-per-minute",
                str(args.seconds_per_minute),
                "--timeout",
                str(args.timeout),
                cwd=ROOT,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            with log_path.open("w", encoding="utf-8") as log:
                while line := await process.stdout.readline():
                    text = line.decode("utf-8", errors="replace").rstrip()
                    log.write(text + "\n")
                    log.flush()
                    try:
                        message = json.loads(text)
                    except ValueError:
                        continue
                    if "started" in message:
                        record["run_id"] = message["started"]
                        record["report"] = message["report"]
                        print(
                            json.dumps({"problem": record["problem"], "started": record["run_id"]}),
                            flush=True,
                        )
                    elif "elapsed_s" in message:
                        record["progress"] = message
                    elif "finished" in message:
                        record["result"] = message
                    save()
            record["returncode"] = await process.wait()
            record["completed_at"] = datetime.now(timezone.utc).isoformat()
            record["status"] = "COMPLETED" if record["returncode"] == 0 else "ERROR"
            if record.get("report"):
                report = json.loads(Path(record["report"]).read_text(encoding="utf-8"))
                app = report.get("application", {})
                record["outcomes"] = [case["status"] for case in app.get("cases", [])]
                record["event_statuses"] = {
                    status: sum(e["status"] == status for e in app.get("events", []))
                    for status in ["DONE", "PENDING", "RETRY", "FAILED"]
                }
                record["llm_calls"] = len(app.get("llm_usage", []))
                record["estimated_cost_usd"] = app.get("estimated_cost_usd", 0)
                record["recorded_error_count"] = len(app.get("errors", []))
                record["all_cases_closed"] = all(
                    case.get("closed_at") for case in report.get("remote_run", {}).get("cases", [])
                )
                record["timed_out"] = bool(report.get("timed_out"))
            save()
            print(
                json.dumps(
                    {
                        "problem": record["problem"],
                        "run": record.get("run_id"),
                        "status": record["status"],
                        "outcomes": record.get("outcomes"),
                        "errors": record.get("recorded_error_count"),
                        "cost_usd": record.get("estimated_cost_usd"),
                    }
                ),
                flush=True,
            )

    await asyncio.gather(*(scenario(record) for record in manifest["scenarios"]))
    manifest["status"] = "COMPLETED"
    manifest["completed_at"] = datetime.now(timezone.utc).isoformat()
    save()
    print(
        json.dumps(
            {
                "matrix_completed": str(manifest_path),
                "completed": sum(r["status"] == "COMPLETED" for r in manifest["scenarios"]),
                "errors": sum(r["status"] == "ERROR" for r in manifest["scenarios"]),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--problems",
        nargs="+",
        default=[*[f"test-{n}" for n in range(2, 9)], *[f"D{n}" for n in range(2, 13)]],
    )
    parser.add_argument("--seconds-per-minute", type=int, default=9)
    parser.add_argument("--concurrency", type=int, choices=[1, 2], default=2)
    parser.add_argument("--timeout", type=int, default=900)
    asyncio.run(main(parser.parse_args()))
