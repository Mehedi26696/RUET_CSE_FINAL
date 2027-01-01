import asyncio
import logging
from datetime import datetime

from sqlalchemy import select, text

from app.agent.cost_tracker import PostgresCostCallback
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
                CaseStep(case_uuid=case.id, kind="ACTION_RESULT", summary=action.payload["type"], data=result)
            )
            if result.get("status") in ("REJECTED", "REFUSED"):
                await record_error("BANK_REJECTION", result.get("reason", "unknown"), run.id)
            if result.get("freeze_id") and result.get("status") == "ACCEPTED":
                freeze = await db.scalar(
                    select(Freeze).where(
                        Freeze.run_uuid == run.id, Freeze.city_freeze_id == result["freeze_id"]
                    )
                )
                if action.payload["type"] == "REQUEST_FREEZE" and not freeze:
                    account = context["accounts"][action.payload["account_id"]]
                    freeze = Freeze(
                        run_uuid=run.id,
                        case_uuid=case.id,
                        city_freeze_id=result["freeze_id"],
                        account_id=account["account_id"],
                        bank=account["bank"],
                        amount=action.payload["amount"],
                        kind=result["kind"],
                        basis=action.payload["basis"],
                        evidence=action.payload["evidence"],
                    )
                    db.add(freeze)
                if freeze:
                    freeze.status = "RELEASED" if action.payload["type"] == "RELEASE_FREEZE" else "ACTIVE"
                    if result.get("kind") is not None:
                        freeze.kind = result["kind"]
                    freeze.basis = action.payload.get("basis", freeze.basis)
                    freeze.expires_at = (
                        datetime.fromisoformat(result["expires_at"]) if result.get("expires_at") else None
                    )
            await db.commit()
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
                        db.add(
                            Document(
                                scope=run.id,
                                document_id=payload["document"]["id"],
                                issuer=payload["bank"],
                                data=payload,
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
                    if case not in cases:
                        cases.append(case)
            await db.commit()
            for case in cases:
                await invoke_case(graph, case, payload)
        await db.commit()


async def run_worker(graph, stop):
    while not stop.is_set():
        async with Session() as db:
            ids = (
                await db.scalars(
                    select(Event.run_uuid)
                    .join(Run, Run.id == Event.run_uuid)
                    .where(run_source_filter(settings().source_env), Event.status.in_(["PENDING", "RETRY"]))
                    .distinct()
                )
            ).all()
        if not ids:
            await asyncio.sleep(0.05)
            continue
        results = await asyncio.gather(
            *(drain_run(run_uuid, graph) for run_uuid in ids), return_exceptions=True
        )
        for result in results:
            if isinstance(result, Exception):
                log.error("Run worker failed", exc_info=(type(result), result, result.__traceback__))
                await record_error("WORKER", str(result))
                await asyncio.sleep(0.2)


async def drain_run(run_uuid, graph):
    async with Session() as lock_db:
        locked = await lock_db.scalar(
            text("SELECT pg_try_advisory_lock(hashtext(:key))"), {"key": "worker:" + run_uuid}
        )
        if not locked:
            return
        try:
            async with Session() as db:
                event = await db.scalar(
                    select(Event)
                    .where(Event.run_uuid == run_uuid, Event.status.in_(["PENDING", "RETRY"]))
                    .order_by(Event.n)
                    .limit(1)
                )
                if not event:
                    return
                try:
                    await handle(run_uuid, event.payload, graph)
                    event.status, event.error = "DONE", None
                    run = await db.get(Run, run_uuid)
                    await db.flush()
                    done = set(
                        (
                            await db.scalars(
                                select(Event.n).where(Event.run_uuid == run_uuid, Event.status == "DONE")
                            )
                        ).all()
                    )
                    while run.last_event_n + 1 in done:
                        run.last_event_n += 1
                except Exception as exc:
                    log.exception("Event dispatch failed")
                    event.attempts += 1
                    event.status = "FAILED" if event.attempts >= 5 else "RETRY"
                    from app.logging_config import redact

                    event.error = redact(str(exc))
                    await record_error("DISPATCH", event.error, run_uuid, {"n": event.n})
                    await asyncio.sleep(min(2, 0.2 * 2**event.attempts))
                await db.commit()
        finally:
            await lock_db.execute(
                text("SELECT pg_advisory_unlock(hashtext(:key))"), {"key": "worker:" + run_uuid}
            )
