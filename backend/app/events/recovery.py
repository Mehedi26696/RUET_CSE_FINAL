from sqlalchemy import select

from app.city_client.client import city, record_error
from app.config import settings
from app.db.models import Action, Case, Event, Run, run_source_filter
from app.db.session import Session
from app.events.webhook import adapter, persist_event


async def recover():
    async with Session() as db:
        runs = (
            await db.scalars(
                select(Run).where(
                    run_source_filter(settings().source_env), Run.status.in_(["JOINING", "RUNNING"])
                )
            )
        ).all()
    for run in runs:
        try:
            remote = await city.request("GET", f"/v1/runs/{run.city_run_id}", run_uuid=run.id)
            all_events = await city.request(
                "GET", f"/v1/runs/{run.city_run_id}/inbox", run_uuid=run.id, params={"after": 0}
            )
            async with Session() as db:
                anchor = await db.scalar(
                    select(Event)
                    .where(Event.run_uuid == run.id, Event.kind == "BANK_JOINED")
                    .order_by(Event.n)
                    .limit(1)
                )
            first = next(
                (
                    e
                    for e in all_events["events"]
                    if e["kind"] == "BANK_JOINED" and (not anchor or e["n"] == anchor.n)
                ),
                None,
            )
            if anchor and first and anchor.payload.get("token") != first["token"]:
                async with Session.begin() as db:
                    row = await db.get(Run, run.id)
                    row.status = "ENDED"
                for event in all_events["events"]:
                    await persist_event(adapter.validate_python(event).model_dump(mode="json"))
                continue  # Never resend an old generation's actions into a restarted Runner.
            inbox = await city.request(
                "GET",
                f"/v1/runs/{run.city_run_id}/inbox",
                run_uuid=run.id,
                params={"after": run.last_event_n},
            )
            for payload in sorted(inbox["events"], key=lambda e: e["n"]):
                await persist_event(adapter.validate_python(payload).model_dump(mode="json"), run.id)
            async with Session() as db:
                actions = (
                    await db.scalars(select(Action).where(Action.run_uuid == run.id, Action.status == "PENDING"))
                ).all()
            for action in actions:
                if not action.city_action_id and remote["status"] != "ENDED":
                    async with Session.begin() as db:
                        case = await db.get(Case, action.case_uuid)
                        result = await city.request(
                            "POST",
                            f"/v1/runs/{run.city_run_id}/cases/{case.city_case_id}/actions",
                            run_uuid=run.id,
                            key=action.idempotency_key,
                            body=action.payload,
                        )
                        row = await db.get(Action, action.id)
                        row.city_action_id, row.status = result["action_id"], "STARTED"
        except Exception as exc:  # noqa: BLE001 - recovery boundary persists every error
            await record_error("RECOVERY", str(exc), run.id)
