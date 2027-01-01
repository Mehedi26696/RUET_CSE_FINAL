import asyncio
import logging
import time
from datetime import datetime

from sqlalchemy import select

from app.agent import casework
from app.agent.cost_tracker import PostgresCostCallback
from app.agent.locks import AI_SLOTS, case_lock, forget_run
from app.agent.money import TEMPORARY_LASTS
from app.city_client.client import city, record_error
from app.config import settings
from app.db.models import Action, Case, CaseStep, Document, Event, Freeze, Run, run_source_filter
from app.db.session import Session

log = logging.getLogger(__name__)


async def invoke_case(graph, case, payload):
    config = {
        "configurable": {"thread_id": f"{case.run_uuid}:{case.id}:{payload['n']}"},
        "callbacks": [PostgresCostCallback(case.run_uuid, case.id, "graph")],
        "recursion_limit": 40,
    }
    previous = await graph.aget_state(config)
    if previous.values and not previous.next:
        return  # Already completed: do not repeat external effects after a crash.
    if await casework.prepare(case.id, payload):
        return  # Code could take the next step. No AI call was needed.
    await graph.ainvoke(
        None if previous.next else {"case_uuid": case.id, "event": payload, "iteration": 0, "done": False},
        config=config,
    )


async def handle(run_uuid, payload, graph):
    kind = payload["kind"]
    async with Session() as db:
        run = await db.get(Run, run_uuid)
        base = f"/v1/runs/{run.city_run_id}"
        if kind == "BANK_JOINED":
            await city.request(
                "POST",
                f"{base}/banks/{payload['bank']}/connect",
                run_uuid=run.id,
                body={"token": payload["token"]},
            )
        elif kind == "RUN_STARTED":
            run.status = "RUNNING"
            run.starts_at = datetime.fromisoformat(payload["starts_at"])
            run.clock = {key: payload[key] for key in ("starts_at", "ends_at", "seconds_per_minute")}
        elif kind == "RUN_ENDED":
            run.status = "ENDED"
        elif kind == "MESSAGE":
            case = await db.scalar(
                select(Case).where(Case.run_uuid == run.id, Case.message_id == payload["id"])
            )
            if not case:
                case = Case(
                    run_uuid=run.id,
                    message_id=payload["id"],
                    bank=payload["bank"],
                    context={"message": payload, "evidence": [], "accounts": {}, "transfers": {}},
                )
                db.add(case)
                await db.commit()
            await invoke_case(graph, case, payload)
        elif kind == "ACTION_RESULT":
            action = await db.scalar(
                select(Action).where(Action.run_uuid == run.id, Action.city_action_id == payload["action_id"])
            )
            if not action:
                raise RuntimeError("Action result has no durable outbox record yet")
            action.result, action.status = payload["result"], "DONE"
            case = await db.get(Case, action.case_uuid)
            context = dict(case.context)
            context["results"] = {
                **context.get("results", {}),
                payload["action_id"]: {"request": action.payload, "result": action.result},
            }
            evidence = list(context.get("evidence", []))
            for field in ("evidence_id", "approval_id"):
                if action.result.get(field):
                    evidence.append(action.result[field])
            context["evidence"] = list(set(evidence))
            case.set_context(context)
            result = action.result
            db.add(
                CaseStep(
                    case_uuid=case.id,
                    kind="ACTION_RESULT",
                    summary=casework.describe_result(action.payload, result),
                    data=result,
                )
            )
            if result.get("status") in ("REJECTED", "REFUSED"):
                await record_error("BANK_REJECTION", result.get("reason", "unknown"), run.id)
            if result.get("freeze_id") and result.get("status") == "ACCEPTED":
                freeze = await db.scalar(
                    select(Freeze).where(
                        Freeze.run_uuid == run.id, Freeze.city_freeze_id == result["freeze_id"]
                    )
                )
                at = datetime.fromisoformat(payload["at"]) if payload.get("at") else None
                if action.payload["type"] == "REQUEST_FREEZE" and not freeze:
                    freeze = casework.record_freeze(db, case, action, result, at)
                elif freeze:
                    freeze.status = "RELEASED" if action.payload["type"] == "RELEASE_FREEZE" else "ACTIVE"
                    if result.get("kind") is not None:
                        freeze.kind = result["kind"]
                    freeze.basis = action.payload.get("basis", freeze.basis)
                    # The city doesn't send an end time. It counts from each acceptance.
                    freeze.expires_at = at + TEMPORARY_LASTS if freeze.kind == "TEMPORARY" and at else None
            await db.commit()
            if action.payload["type"] == "LIST_REQUESTS":
                await casework.reconcile(case.id, result.get("requests") or [])
            await invoke_case(graph, case, payload)
        elif kind in ("CALLER_UPDATE", "TRANSFER_SEEN", "FREEZE_LAPSED", "RULE_CHANGE"):
            cases = []
            if kind == "CALLER_UPDATE":
                case = await db.scalar(
                    select(Case).where(Case.run_uuid == run.id, Case.message_id == payload["message_id"])
                )
                if case:
                    context = dict(case.context)
                    context["updates"] = [*context.get("updates", []), payload]
                    if payload.get("evidence_id"):
                        context["evidence"] = list(
                            set(context.get("evidence", []) + [payload["evidence_id"]])
                        )
                    case.set_context(context)
                    cases = [case]
            elif kind == "TRANSFER_SEEN":
                action = await db.scalar(
                    select(Action).where(
                        Action.run_uuid == run.id, Action.city_action_id == payload["action_id"]
                    )
                )
                if action:
                    cases = [await db.get(Case, action.case_uuid)]
            else:
                if kind == "RULE_CHANGE":
                    row = await db.scalar(
                        select(Document).where(
                            Document.scope == run.id, Document.document_id == payload["document"]["id"]
                        )
                    )
                    if not row:
                        document = await casework.understand_rule(run.id, payload["document"])
                        db.add(
                            Document(
                                scope=run.id,
                                document_id=payload["document"]["id"],
                                issuer=payload["bank"],
                                data={**payload, "document": document},
                            )
                        )
                    ids = payload["freezes_under_review"]
                else:
                    ids = [payload["freeze_id"]]
                freezes = (
                    await db.scalars(
                        select(Freeze).where(Freeze.run_uuid == run.id, Freeze.city_freeze_id.in_(ids))
                    )
                ).all()
                for freeze in freezes:
                    freeze.status = "UNDER_REVIEW" if kind == "RULE_CHANGE" else "LAPSED"
                    case = await db.get(Case, freeze.case_uuid)
                    if kind == "FREEZE_LAPSED" and case not in cases:
                        cases.append(case)
            await db.commit()
            for case in cases:
                await invoke_case(graph, case, payload)
        await db.commit()


CONTROL = ("BANK_JOINED", "RUN_STARTED", "RUN_ENDED")


async def route(db, event: Event) -> tuple[str | None, bool]:
    """Which queue an event belongs to, and whether it has to wait for its action to be saved."""
    payload, run_uuid = event.payload, event.run_uuid
    if event.kind in CONTROL:
        return f"{run_uuid}:control:{payload.get('bank', '')}", False
    if event.kind == "RULE_CHANGE":
        return f"{run_uuid}:rules", False
    if event.kind == "MESSAGE":
        return f"{run_uuid}:{payload['id']}", False
    if event.kind == "CALLER_UPDATE":
        return f"{run_uuid}:{payload['message_id']}", False
    if event.kind == "FREEZE_LAPSED":
        case_id = await db.scalar(
            select(Freeze.case_uuid).where(
                Freeze.run_uuid == run_uuid, Freeze.city_freeze_id == payload["freeze_id"]
            )
        )
    else:
        case_id = await db.scalar(
            select(Action.case_uuid).where(
                Action.run_uuid == run_uuid, Action.city_action_id == payload["action_id"]
            )
        )
        if not case_id:
            return None, True
    message_id = await db.scalar(select(Case.message_id).where(Case.id == case_id)) if case_id else "none"
    return f"{run_uuid}:{message_id}", False


async def adopt(event: Event) -> bool:
    """A result for an action whose id we never learned, because the request had timed out."""
    async with Session.begin() as db:
        run = await db.get(Run, event.run_uuid)
        remote = await city.request(
            "GET", f"/v1/runs/{run.city_run_id}/actions/{event.payload['action_id']}", run_uuid=run.id
        )
        action = await db.scalar(
            select(Action)
            .join(Case, Case.id == Action.case_uuid)
            .where(
                Action.run_uuid == run.id,
                Case.city_case_id == remote["case_id"],
                Action.city_action_id.is_(None),
                Action.payload["type"].as_string() == remote["type"],
            )
            .order_by(Action.created_at)
            .limit(1)
        )
        if action:
            action.city_action_id = event.payload["action_id"]
        return bool(action)


async def process(event_id: str, graph) -> float:
    """Handle one event. Returns how long to wait before trying it again, or 0 when it is finished."""
    async with Session() as db:
        event = await db.get(Event, event_id)
        run = await db.get(Run, event.run_uuid)
    error = None
    try:
        if run.status == "ENDED" and event.kind not in CONTROL:
            log.info("Skipped an event of a finished run")
        elif event.kind in CONTROL or event.kind == "RULE_CHANGE":
            await handle(event.run_uuid, event.payload, graph)
        else:
            async with AI_SLOTS:
                await handle(event.run_uuid, event.payload, graph)
    except Exception as exc:  # noqa: BLE001 - worker boundary persists every error
        from app.logging_config import redact

        log.exception("Event dispatch failed")
        error = redact(str(exc) or type(exc).__name__)
        await record_error("DISPATCH", error, event.run_uuid, {"n": event.n})
    async with Session.begin() as db:
        event = await db.get(Event, event_id)
        event.error = error
        if error:
            event.attempts += 1
        event.status = "DONE" if not error else "FAILED" if event.attempts >= 5 else "RETRY"
        await db.flush()
        run = await db.get(Run, event.run_uuid, with_for_update=True)
        done = set(
            (
                await db.scalars(
                    select(Event.n).where(Event.run_uuid == run.id, Event.status == "DONE", Event.n > run.last_event_n)
                )
            ).all()
        )
        while run.last_event_n + 1 in done:
            run.last_event_n += 1
        return min(4, 0.4 * 2**event.attempts) if event.status == "RETRY" else 0


async def run_worker(graph, stop):
    """Cases run at the same time. Events of one case keep their order."""
    queues: dict[str, asyncio.Task] = {}
    busy: set[str] = set()
    unknown: dict[str, float] = {}

    async def work(lane, event_id, before):
        try:
            if before:
                await asyncio.wait([before])
            run_uuid, _, message_id = lane.partition(":")
            async with case_lock(run_uuid, message_id):
                while delay := await process(event_id, graph):
                    await asyncio.sleep(delay)
        except Exception as exc:  # noqa: BLE001
            log.exception("Run worker failed")
            await record_error("WORKER", str(exc))
            await asyncio.sleep(0.5)
        finally:
            busy.discard(event_id)

    while not stop.is_set():
        try:
            async with Session() as db:
                events = (
                    await db.scalars(
                        select(Event)
                        .join(Run, Run.id == Event.run_uuid)
                        .where(
                            run_source_filter(settings().source_env),
                            Event.status.in_(["PENDING", "RETRY"]),
                            Event.id.not_in(busy),
                        )
                        .order_by(Event.n)
                        .limit(100)
                    )
                ).all()
                # A reported theft goes before a question when both are waiting for a free slot.
                events = sorted(
                    events,
                    key=lambda e: (e.kind not in CONTROL, e.kind == "MESSAGE" and not e.payload.get("transfer_ref")),
                )
                for event in events:
                    lane, wait = await route(db, event)
                    if wait:
                        since = unknown.setdefault(event.id, time.monotonic())
                        if time.monotonic() - since > 3:
                            unknown[event.id] = time.monotonic() + 5
                            if not await adopt(event):
                                busy.add(event.id)
                                lane = f"{event.run_uuid}:unknown"
                                await record_error(
                                    "DISPATCH", "Result for an action that isn't ours", event.run_uuid, {"n": event.n}
                                )
                                async with Session.begin() as change:
                                    (await change.get(Event, event.id)).status = "DONE"
                        continue
                    unknown.pop(event.id, None)
                    busy.add(event.id)
                    before = queues.get(lane)
                    queues[lane] = asyncio.create_task(
                        work(lane, event.id, before if before and not before.done() else None)
                    )
                    if event.kind == "RUN_ENDED":
                        forget_run(event.run_uuid)
            for lane in [k for k, task in queues.items() if task.done()]:
                del queues[lane]
        except Exception as exc:  # noqa: BLE001 - the worker must survive a database restart
            log.exception("Worker poll failed")
            try:
                await record_error("WORKER", str(exc))
            except Exception:  # noqa: BLE001
                log.error("The error log is unavailable")
            await asyncio.sleep(1)
        await asyncio.sleep(0.05)
    for task in queues.values():
        task.cancel()
