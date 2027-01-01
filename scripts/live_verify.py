"""Exercise the real service, real DeepSeek and official Byte City Runner.

Run from the repository root with backend/.venv/Scripts/python.exe on Windows.
No mocks, invented upstream endpoints, or credentials are written to reports.
"""

import argparse
import asyncio
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import time
import uuid
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from dotenv import dotenv_values
import httpx

VALUES = dotenv_values(ROOT / "backend/.env")
os.environ["DATABASE_URL"] = VALUES["DATABASE_URL"].replace("@postgres:5432/", "@127.0.0.1:55432/")

from sqlalchemy import select
from app.agent.currency import cost_bdt
from app.db.models import Action, Case, CaseStep, ErrorLog, Event, Freeze, LLMUsage, Run
from app.db.session import Session, engine
from app.logging_config import redact

SECRET_KEYS = {"token", "code", "phone", "password", "authorization", "api_key", "password_hash"}
SECRET_VALUES = [
    VALUES.get(k) for k in ("CITY_KEY", "DEEPSEEK_API_KEY", "JWT_SECRET", "ADMIN_PASSWORD") if VALUES.get(k)
]


def clean(value):
    if isinstance(value, dict):
        return {k: "[REDACTED]" if k.lower() in SECRET_KEYS else clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, str):
        for secret in SECRET_VALUES:
            value = value.replace(secret, "[REDACTED]")
        return redact(value)
    return value


async def snapshot(run_id):
    async with Session() as db:
        run = await db.scalar(
            select(Run).where(Run.city_run_id == run_id).order_by(Run.created_at.desc()).limit(1)
        )
        if not run:
            return {"persisted": False}
        cases = (await db.scalars(select(Case).where(Case.run_uuid == run.id))).all()
        ids = [c.id for c in cases]
        events = (await db.scalars(select(Event).where(Event.run_uuid == run.id).order_by(Event.n))).all()
        actions = (
            await db.scalars(select(Action).where(Action.run_uuid == run.id).order_by(Action.created_at))
        ).all()
        freezes = (await db.scalars(select(Freeze).where(Freeze.run_uuid == run.id))).all()
        usage = (await db.scalars(select(LLMUsage).where(LLMUsage.run_uuid == run.id))).all()
        steps = (
            await db.scalars(
                select(CaseStep).where(CaseStep.case_uuid.in_(ids)).order_by(CaseStep.created_at)
            )
        ).all()
        errors = (
            await db.scalars(
                select(ErrorLog).where(ErrorLog.run_uuid == run.id).order_by(ErrorLog.created_at)
            )
        ).all()
        total = sum(float(u.cost_usd or 0) for u in usage)
        return {
            "persisted": True,
            "run_uuid": run.id,
            "status": run.status,
            "last_event_n": run.last_event_n,
            "events": [
                {"n": e.n, "kind": e.kind, "status": e.status, "attempts": e.attempts, "error": e.error}
                for e in events
            ],
            "cases": [
                {
                    "id": c.id,
                    "city_case_id": c.city_case_id,
                    "bank": c.bank,
                    "status": c.status,
                    "collected_evidence": c.context.get("evidence", []),
                    "read_attachments": c.context.get("attachments_text", []),
                }
                for c in cases
            ],
            "actions": [
                {
                    "id": a.city_action_id,
                    "case_uuid": a.case_uuid,
                    "status": a.status,
                    "request": a.payload,
                    "result": a.result,
                    "ready_at": a.ready_at,
                }
                for a in actions
            ],
            "freezes": [
                {
                    "id": f.city_freeze_id,
                    "bank": f.bank,
                    "account_id": f.account_id,
                    "amount": f.amount,
                    "kind": f.kind,
                    "status": f.status,
                    "basis": f.basis,
                }
                for f in freezes
            ],
            "llm_usage": [
                {
                    "role": u.task_role,
                    "model": u.model_name,
                    "input_tokens": u.input_tokens,
                    "output_tokens": u.output_tokens,
                    "cost_usd": float(u.cost_usd) if u.cost_usd is not None else None,
                }
                for u in usage
            ],
            "estimated_cost_usd": total,
            "estimated_cost_bdt": cost_bdt(total),
            "input_tokens": sum(u.input_tokens for u in usage),
            "output_tokens": sum(u.output_tokens for u in usage),
            "unpriced_calls": sum(u.cost_usd is None for u in usage),
            "steps": [
                {"case_uuid": s.case_uuid, "kind": s.kind, "summary": s.summary, "data": s.data}
                for s in steps
            ],
            "errors": [{"category": e.category, "message": e.message, "data": e.data} for e in errors],
        }


def summary(data):
    return {
        "status": data.get("status"),
        "events": dict(Counter(e["status"] for e in data.get("events", []))),
        "cases": dict(Counter(c["status"] for c in data.get("cases", []))),
        "actions": len(data.get("actions", [])),
        "freezes": data.get("freezes", []),
        "llm_calls": len(data.get("llm_usage", [])),
        "estimated_cost_usd": data.get("estimated_cost_usd", 0),
        "errors": len(data.get("errors", [])),
    }


def host_city_url():
    parts = urlsplit(VALUES["CITY_URL"])
    if parts.hostname == "host.docker.internal":
        return urlunsplit(
            (parts.scheme, "127.0.0.1" + (f":{parts.port}" if parts.port else ""), parts.path, "", "")
        )
    return VALUES["CITY_URL"]


async def main(args):
    city_origin = host_city_url()
    directory = (
        ROOT
        / "reports"
        / (
            datetime.now(timezone.utc).strftime("live-%Y%m%d-%H%M%S")
            + "-"
            + args.problem
            + "-"
            + uuid.uuid4().hex[:6]
        )
    )
    directory.mkdir(parents=True)
    report = {
        "problem": args.problem,
        "seconds_per_minute": args.seconds_per_minute,
        "test_type": "Production Docker deployment against local official Runner with real DeepSeek",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "restart": None,
    }
    report_path = directory / "report.json"

    def save():
        report_path.write_text(
            json.dumps(clean(report), ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )

    save()
    try:
        async with (
            httpx.AsyncClient(base_url=args.backend_url, timeout=20) as backend,
            httpx.AsyncClient(
                base_url=city_origin, timeout=20, headers={"Authorization": "Bearer " + VALUES["CITY_KEY"]}
            ) as city,
        ):
            ready = await backend.get("/ready")
            ready.raise_for_status()
            report["readiness"] = ready.json()
            login = await backend.post(
                "/api/auth/login", json={"email": VALUES["ADMIN_EMAIL"], "password": VALUES["ADMIN_PASSWORD"]}
            )
            login.raise_for_status()
            event = {
                "kind": "CONNECTION_CHECK",
                "run_id": "R-0",
                "n": 0,
                "at": datetime.now(timezone.utc).isoformat(),
            }
            start = time.perf_counter()
            check = await backend.post(
                "/events", json=event, headers={"Authorization": "Bearer " + VALUES["CITY_KEY"]}
            )
            report["connection_check"] = {
                "status": check.status_code,
                "latency_ms": round((time.perf_counter() - start) * 1000, 3),
                "body": check.json(),
            }
            check.raise_for_status()
            forbidden = await backend.post("/events", json=event)
            report["unauthenticated_webhook_status"] = forbidden.status_code
            created = await city.post(
                "/v1/runs",
                json={
                    "problem": args.problem,
                    "team_url": args.team_url,
                    "seconds_per_minute": args.seconds_per_minute,
                },
            )
            created.raise_for_status()
            run_id = created.json()["run_id"]
            report["city_run_id"] = run_id
            save()
            print(
                json.dumps({"started": run_id, "problem": args.problem, "report": str(report_path)}),
                flush=True,
            )
            started = time.monotonic()
            ended_at = None
            last_data = {}
            while time.monotonic() - started < args.timeout:
                remote = await city.get(f"/v1/runs/{run_id}")
                remote.raise_for_status()
                report["remote_run"] = remote.json()
                last_data = await snapshot(run_id)
                report["application"] = last_data
                report["elapsed_s"] = round(time.monotonic() - started, 2)
                save()
                print(
                    json.dumps(
                        clean(
                            {
                                "elapsed_s": report["elapsed_s"],
                                "city_time": remote.json()["at"],
                                **summary(last_data),
                            }
                        ),
                        default=str,
                    ),
                    flush=True,
                )
                if (
                    args.restart_after
                    and report["restart"] is None
                    and time.monotonic() - started >= args.restart_after
                    and remote.json()["status"] == "RUNNING"
                ):
                    before = {
                        "run_uuid": last_data.get("run_uuid"),
                        "last_event_n": last_data.get("last_event_n"),
                        "llm_calls": len(last_data.get("llm_usage", [])),
                        "actions": len(last_data.get("actions", [])),
                    }
                    result = await asyncio.to_thread(
                        subprocess.run,
                        ["docker", "compose", "--env-file", "backend/.env", "restart", "backend"],
                        cwd=ROOT,
                        capture_output=True,
                        text=True,
                    )
                    report["restart"] = {"before": before, "command_returncode": result.returncode}
                    print(json.dumps({"backend_restart": result.returncode}), flush=True)
                    for _ in range(30):
                        try:
                            r = await backend.get("/ready")
                            if r.is_success:
                                report["restart"]["ready_after_restart"] = r.json()
                                break
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(1)
                    save()
                if remote.json()["status"] == "ENDED":
                    ended_at = ended_at or time.monotonic()
                    if (
                        all(e["status"] in ("DONE", "FAILED") for e in last_data.get("events", []))
                        and last_data.get("status") == "ENDED"
                    ):
                        break
                    if time.monotonic() - ended_at > 45:
                        break
                await asyncio.sleep(15)
            else:
                report["timed_out"] = True
                stopped = await city.post(f"/v1/runs/{run_id}/stop")
                report["stop_status"] = stopped.status_code
            inbox = await city.get(f"/v1/runs/{run_id}/inbox", params={"after": 0})
            inbox.raise_for_status()
            report["official_inbox"] = inbox.json()
            report["application"] = await snapshot(run_id)
            report["completed_at"] = datetime.now(timezone.utc).isoformat()
            save()
            print(
                json.dumps(
                    clean({"finished": run_id, "report": str(report_path), **summary(report["application"])}),
                    default=str,
                ),
                flush=True,
            )
    except Exception as exc:
        report["test_error"] = clean(str(exc))
        save()
        raise
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--problem", default="D1")
    parser.add_argument("--seconds-per-minute", type=int, default=9)
    parser.add_argument("--backend-url", default="http://127.0.0.1:8000")
    parser.add_argument("--team-url", default="http://host.docker.internal:8000/events")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--restart-after", type=int, default=0)
    arguments = parser.parse_args()
    parent_ids = {os.getppid()}
    if os.name == "nt":
        # Windows virtualenv launchers add one redirector process between matrix and worker.
        ancestor = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {os.getppid()}').ParentProcessId",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if ancestor.isdigit():
            parent_ids.add(int(ancestor))
    # A running matrix can change the speed of future subprocesses without altering active runs.
    for control_path in sorted((ROOT / "reports").glob("matrix-*/control.json"), reverse=True):
        control = json.loads(control_path.read_text(encoding="utf-8"))
        if control.get("parent_pid") in parent_ids:
            seconds = control.get("seconds_per_minute", arguments.seconds_per_minute)
            if not isinstance(seconds, int) or not 1 <= seconds <= 600:
                raise ValueError("Invalid controlled test-clock speed")
            arguments.seconds_per_minute = seconds
            print(json.dumps({"clock_control": str(control_path), "seconds_per_minute": seconds}), flush=True)
            break
    asyncio.run(main(arguments))
