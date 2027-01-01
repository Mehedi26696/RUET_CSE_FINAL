import asyncio
from datetime import datetime

from sqlalchemy import select, text

from app.agent.graph import get_rules, submit_action
from app.city_client.client import city, record_error
from app.config import settings
from app.db.models import Action, Case, CaseStep, Freeze, Run, run_source_filter
from app.db.session import Session
from app.rules.bank_matrix import validate_freeze
from app.rules.engine import RuleViolation


async def review_freeze(freeze_id: str):
    async with Session() as db:
        freeze = await db.get(Freeze, freeze_id)
        run = await db.get(Run, freeze.run_uuid)
        if run.status != "RUNNING":
            return
        locked = await db.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"), {"key": "worker:" + run.id}
        )
        if not locked:
            return
        case = await db.get(Case, freeze.case_uuid)
        if freeze.city_freeze_id in case.context.get("external_freeze_ids", []):
            return
        pending = (
            await db.scalars(select(Action).where(Action.case_uuid == case.id, Action.status != "DONE"))
        ).all()
        if any(a.payload.get("freeze_id") == freeze.city_freeze_id for a in pending):
            return
        state = await city.request("GET", f"/v1/runs/{run.city_run_id}", run_uuid=run.id)
        now = datetime.fromisoformat(state["at"])
        account = case.context.get("accounts", {}).get(freeze.account_id)
        if not account:
            raise RuleViolation("Freeze watch has no collected account record")
        store, changes = await get_rules(run.id)
        basis = freeze.basis
        for change in changes:
            if change["withdrawn"] == basis:
                basis = change["document"]["id"]
        evidence = list(set(freeze.evidence + case.context.get("evidence", [])))
        body = {
            "type": "CONFIRM_FREEZE",
            "freeze_id": freeze.city_freeze_id,
            "basis": basis,
            "evidence": evidence,
        }
        try:
            validate_freeze(
                store,
                {**body, "amount": freeze.amount},
                account,
                now,
                changes=changes,
                verified_evidence=case.context.get("evidence", []),
            )
        except RuleViolation as exc:
            # Collect GD proactively. Renew Neon temporary freezes before their 30-minute lease ends.
            if str(exc) == "POLICE_REPORT_REQUIRED":
                asked = await db.scalar(
                    select(Action).where(
                        Action.case_uuid == case.id, Action.payload["info"].as_string() == "POLICE_REPORT"
                    )
                )
                if not asked:
                    await submit_action(
                        case.id,
                        {"type": "ASK_CALLER", "info": "POLICE_REPORT"},
                        f"watch-police:{freeze.city_freeze_id}",
                    )
                remaining = (freeze.expires_at - now).total_seconds() / 60 if freeze.expires_at else 99
                if remaining <= 9 and not any(
                    a.payload["type"] == "REQUEST_FREEZE" and a.payload.get("account_id") == freeze.account_id
                    for a in pending
                ):
                    renewal = {
                        "type": "REQUEST_FREEZE",
                        "account_id": freeze.account_id,
                        "amount": freeze.amount,
                        "basis": basis,
                        "evidence": evidence,
                    }
                    validate_freeze(store, renewal, account, now, changes=changes, verified_evidence=evidence)
                    await submit_action(
                        case.id, renewal, f"renew:{freeze.city_freeze_id}:{freeze.expires_at}"
                    )
            else:
                db.add(
                    CaseStep(
                        case_uuid=case.id,
                        kind="UNSURE",
                        summary=f"Rule review blocked: {exc}",
                        data={"freeze_id": freeze.city_freeze_id},
                    )
                )
                await db.commit()
                raise
            return
        await submit_action(case.id, body, f"confirm:{freeze.city_freeze_id}:{basis}")


async def watch(graph, stop):
    while not stop.is_set():
        async with Session() as db:
            watches = (
                await db.scalars(
                    select(Freeze)
                    .join(Run, Run.id == Freeze.run_uuid)
                    .where(
                        Run.status == "RUNNING",
                        run_source_filter(settings().source_env),
                        Freeze.status.in_(["ACTIVE", "UNDER_REVIEW"]),
                        (Freeze.kind == "TEMPORARY") | (Freeze.status == "UNDER_REVIEW"),
                    )
                )
            ).all()
        for freeze in watches:
            try:
                await review_freeze(freeze.id)
            except Exception as exc:
                await record_error("FREEZE_WATCH", str(exc), freeze.run_uuid)
        await asyncio.sleep(1)
