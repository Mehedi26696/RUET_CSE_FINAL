"""Time-driven work: confirm and renew freezes, wake quiet cases, and close before the run ends."""

import asyncio
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.agent import casework, money
from app.agent.graph import get_rules, submit_action
from app.agent.locks import AI_SLOTS, case_lock
from app.city_client.client import city, record_error
from app.config import settings
from app.db.models import Case, CaseStep, Event, Freeze, Run, run_source_filter
from app.db.session import Session
from app.events.dispatcher import invoke_case
from app.rules.policy import freeze_routes

log = logging.getLogger(__name__)
RENEW_BEFORE = timedelta(minutes=10)  # A renewal takes about 6 city minutes.
CLOSE_BEFORE = timedelta(minutes=8)
LAST_CALL = timedelta(minutes=3)
QUIET = timedelta(minutes=4)
MAX_NUDGES = 3


class Clock:
    """City time from one reading, so that watching doesn't use up the request limit."""

    def __init__(self):
        self.readings: dict[str, tuple[datetime, float]] = {}

    async def now(self, run) -> datetime | None:
        """None when the run has ended, for example while this service was down."""
        at, read = self.readings.get(run.id, (None, 0.0))
        passed = time.monotonic() - read
        if at is None or passed > 15:
            state = await city.request("GET", f"/v1/runs/{run.city_run_id}", run_uuid=run.id)
            if state["status"] == "ENDED":
                async with Session.begin() as db:
                    (await db.get(Run, run.id)).status = "ENDED"
                return None
            at, read, passed = datetime.fromisoformat(state["at"]), time.monotonic(), 0
            self.readings[run.id] = (at, read)
        return at + timedelta(minutes=passed / (run.clock.get("seconds_per_minute") or 9))


async def tend_freeze(freeze_id: str, now: datetime):
    """Confirm a temporary or reviewed freeze as soon as the evidence allows it, or keep it alive."""
    async with Session() as db:
        freeze = await db.get(Freeze, freeze_id)
        case = await db.get(Case, freeze.case_uuid)
        if case.status != "OPEN" or freeze.status not in ("ACTIVE", "UNDER_REVIEW"):
            return
        if freeze.kind != "TEMPORARY" and freeze.status != "UNDER_REVIEW":
            return
        rows, _ = await casework.case_rows(db, case)
        actions = casework.action_rows(rows)
        store, changes = await get_rules(freeze.run_uuid)
        context = case.context
    if any(
        a["status"] != "DONE"
        and (
            a["payload"].get("freeze_id") == freeze.city_freeze_id
            or a["payload"]["type"] == "REQUEST_FREEZE"
            and a["payload"]["account_id"] == freeze.account_id
        )
        for a in actions
    ):
        return
    routes = freeze_routes(store, freeze.bank, now, changes)
    route = next((r for r in routes if r.basis == freeze.basis), routes[0] if routes else None)
    if not route:
        return
    refs = context.get("stolen_refs") or [e for e in freeze.evidence if e.startswith("TX-")]
    statements = [e for e in context.get("evidence", []) if e.startswith("ST-")]
    police = money.police_files(context, refs)
    evidence = [e for e in freeze.evidence if not e.startswith(("ST-", "F-"))]
    evidence += statements[-1:] + police[:1]
    limit = route.confirm_police_above if route.confirm_police_above is not None else route.police_above
    tries = sum(
        a["payload"].get("freeze_id") == freeze.city_freeze_id and a["payload"]["type"] == "CONFIRM_FREEZE"
        for a in actions
    )
    questions = []
    if route.statement and not statements:
        questions, _ = money.ask_for(money.STATEMENTS, actions)
    elif limit is not None and freeze.amount > limit and not police:
        questions, _ = money.ask_for(("POLICE_REPORT",), actions)
    elif tries < 3:
        body = {
            "type": "CONFIRM_FREEZE",
            "freeze_id": freeze.city_freeze_id,
            "basis": route.basis,
            "evidence": evidence,
        }
        await submit_action(case.id, body, f"confirm:{route.basis}:{tries}")
        return
    for question in questions:
        await submit_action(case.id, question, f"tend:{freeze.city_freeze_id}")
    if freeze.kind == "TEMPORARY" and freeze.expires_at and freeze.expires_at - now <= RENEW_BEFORE and statements:
        body = {
            "type": "REQUEST_FREEZE",
            "account_id": freeze.account_id,
            "amount": freeze.amount,
            "basis": route.basis,
            "evidence": evidence,
        }
        await submit_action(case.id, body, f"renew:{freeze.expires_at.isoformat()}")


async def tend_case(case_id: str, run, graph, now: datetime):
    """Wake a case that went quiet. Close it when the run is about to end."""
    async with Session() as db:
        case = await db.get(Case, case_id)
        if case.status != "OPEN":
            return
        rows, freezes = await casework.case_rows(db, case)
        last = await db.scalar(select(func.max(CaseStep.created_at)).where(CaseStep.case_uuid == case.id))
        spoken = await db.scalar(select(func.now()))
        context = dict(case.context)
    ends = datetime.fromisoformat(run.clock["ends_at"]) if run.clock.get("ends_at") else None
    left = ends - now if ends else timedelta(days=1)
    pending = [a for a in rows if a.status != "DONE"]
    quiet = (spoken - max(last or case.created_at, case.created_at)).total_seconds()
    minute = run.clock.get("seconds_per_minute") or 9
    for action in pending:
        # The bank did not answer in time. Its own list says whether the request arrived.
        asking = any(a.payload["type"] == "LIST_REQUESTS" for a in pending)
        age = (spoken - action.created_at).total_seconds()
        if action.status == "UNKNOWN" and not asking and age > minute:
            await submit_action(case.id, {"type": "LIST_REQUESTS"}, f"list:{len(rows)}")
            return
    if left <= LAST_CALL:
        if not await casework.close_held(case_id):
            await casework.close_without_ai(case_id)
        return
    if left <= CLOSE_BEFORE and not pending:
        if await casework.close_held(case_id) or context.get("final_asked"):
            return
        await mark(case_id, final_asked=True)
        await wake(graph, case, {"kind": "DEADLINE", "n": "deadline", "at": now.isoformat()})
        return
    down = any((a.result or {}).get("status") == casework.RETRYABLE for a in rows[-3:])
    if down and not pending and quiet > minute:
        await wake(graph, case, {"kind": "NUDGE", "n": f"retry-{len(rows)}", "at": now.isoformat()})
        return
    waiting = context.get("ready_close") or any(f.kind == "TEMPORARY" and f.status == "ACTIVE" for f in freezes)
    nudges = context.get("nudges", 0)
    if not pending and not waiting and quiet > QUIET.total_seconds() / 60 * minute and nudges < MAX_NUDGES:
        await mark(case_id, nudges=nudges + 1)
        await wake(graph, case, {"kind": "NUDGE", "n": f"nudge-{nudges}", "at": now.isoformat()})


async def mark(case_id: str, **values):
    async with Session.begin() as db:
        case = await db.get(Case, case_id)
        case.set_context({**case.context, **values})


async def wake(graph, case, event):
    async with AI_SLOTS:
        await invoke_case(graph, case, event)


async def watch(graph, stop):
    clock, running = Clock(), {}

    async def guarded(key, lock, work):
        try:
            async with lock:
                await work
        except Exception as exc:  # noqa: BLE001 - one case must not stop the watch
            log.exception("Watcher step failed")
            await record_error("WATCH", str(exc) or type(exc).__name__, key[0])
            await asyncio.sleep(3)

    def start(run, case, name, work):
        key, lock = (run.id, name), case_lock(run.id, case.message_id)
        if lock.locked() or key in running and not running[key].done():
            work.close()
            return
        running[key] = asyncio.create_task(guarded(key, lock, work))

    while not stop.is_set():
        try:
            async with Session() as db:
                runs = (
                    await db.scalars(
                        select(Run).where(Run.status == "RUNNING", run_source_filter(settings().source_env))
                    )
                ).all()
            for run in runs:
                now = await clock.now(run)
                if now is None:
                    continue
                async with Session() as db:
                    cases = (
                        await db.scalars(select(Case).where(Case.run_uuid == run.id, Case.status == "OPEN"))
                    ).all()
                    freezes = (
                        await db.scalars(
                            select(Freeze).where(
                                Freeze.run_uuid == run.id,
                                Freeze.status.in_(["ACTIVE", "UNDER_REVIEW"]),
                                (Freeze.kind == "TEMPORARY") | (Freeze.status == "UNDER_REVIEW"),
                            )
                        )
                    ).all()
                    waiting = set(
                        (
                            await db.scalars(
                                select(Event.payload["id"].as_string()).where(
                                    Event.run_uuid == run.id,
                                    Event.kind == "MESSAGE",
                                    Event.status.in_(["PENDING", "RETRY"]),
                                )
                            )
                        ).all()
                    )
                by_id = {c.id: c for c in cases}
                for freeze in freezes:
                    if freeze.case_uuid in by_id:
                        start(run, by_id[freeze.case_uuid], f"freeze:{freeze.id}", tend_freeze(freeze.id, now))
                for case in cases:
                    if case.message_id not in waiting:
                        start(run, case, f"case:{case.id}", tend_case(case.id, run, graph, now))
            for key in [k for k, task in running.items() if task.done()]:
                del running[key]
        except Exception as exc:  # noqa: BLE001 - the watch must survive a database or city outage
            log.exception("Watch failed")
            try:
                await record_error("WATCH", str(exc) or type(exc).__name__)
            except Exception:  # noqa: BLE001
                log.error("The error log is unavailable")
            await asyncio.sleep(2)
        await asyncio.sleep(1)
