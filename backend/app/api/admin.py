from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from app.agent.currency import cost_bdt, exchange_metadata
from app.api.auth import public_user, require_admin
from app.api.portal import case_progress, timeline
from app.api.records import attention, case_cost, freeze_list, linked_cases
from app.db.models import Case, CaseStep, ErrorLog, Freeze, LLMUsage, Run, TransferGraph, User
from app.db.session import Session

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)], tags=["Administration"])


@router.get("/banks")
async def banks():
    async with Session() as db:
        return [public_user(u) for u in (await db.scalars(select(User).where(User.role == "OFFICER"))).all()]


class StatusBody(BaseModel):
    status: Literal["APPROVED", "SUSPENDED", "PENDING"]


@router.patch("/banks/{user_id}")
async def set_status(user_id: str, body: StatusBody):
    async with Session.begin() as db:
        officer = await db.get(User, user_id)
        if not officer or officer.role != "OFFICER":
            raise HTTPException(404, "Officer not found")
        officer.status = body.status
        return public_user(officer)


@router.get("/freezes")
async def all_freezes():
    async with Session() as db:
        return await freeze_list(db)


@router.get("/overview")
async def overview():
    async with Session() as db:
        runs = (await db.scalars(select(Run).order_by(Run.created_at.desc()).limit(50))).all()
        cases = (await db.scalars(select(Case).order_by(Case.created_at.desc()).limit(200))).all()
        names = {r.id: r.city_run_id for r in runs}
        flags = await attention(db, cases)
        freezes = (await db.scalars(select(Freeze))).all()
        cost = await db.scalar(select(func.sum(LLMUsage.cost_usd)))
        unknown = await db.scalar(
            select(func.count()).select_from(LLMUsage).where(LLMUsage.cost_usd.is_(None))
        )
        grouped = (
            await db.execute(
                select(
                    LLMUsage.case_uuid,
                    LLMUsage.model_name,
                    func.sum(LLMUsage.cost_usd),
                    func.sum(LLMUsage.input_tokens),
                    func.sum(LLMUsage.output_tokens),
                ).group_by(LLMUsage.case_uuid, LLMUsage.model_name)
            )
        ).all()
        return {
            "runs": [
                {"id": r.id, "city_run_id": r.city_run_id, "status": r.status, "last_event_n": r.last_event_n}
                for r in runs
            ],
            "cases": [
                {
                    "id": c.id,
                    "city_case_id": c.city_case_id,
                    "bank": c.bank,
                    "status": c.status,
                    "created_at": c.created_at,
                    "message": c.context.get("message", {}).get("text"),
                    "run": names.get(c.run_uuid),
                    "progress": case_progress(c),
                    "flags": flags[c.id],
                }
                for c in cases
            ],
            "frozen_amount": sum(f.amount for f in freezes if f.status == "ACTIVE"),
            "total_cost_usd": float(cost or 0),
            "total_cost_bdt": cost_bdt(cost),
            **exchange_metadata(),
            "unpriced_calls": unknown,
            "costs": [
                {
                    "case_uuid": c,
                    "model": m,
                    "cost_usd": float(v or 0),
                    "cost_bdt": cost_bdt(v),
                    "input_tokens": i,
                    "output_tokens": o,
                }
                for c, m, v, i, o in grouped
            ],
        }


@router.get("/cases/{case_uuid}")
async def case_detail(case_uuid: str):
    """The whole record of one case, for the administrator."""
    async with Session() as db:
        case = await db.get(Case, case_uuid)
        if not case:
            raise HTTPException(404, "Case not found")
        steps = (
            await db.scalars(select(CaseStep).where(CaseStep.case_uuid == case.id).order_by(CaseStep.created_at))
        ).all()
        hops = (await db.scalars(select(TransferGraph).where(TransferGraph.case_uuid == case.id))).all()
        freezes = (await db.scalars(select(Freeze).where(Freeze.case_uuid == case.id))).all()
        active = {f.account_id for f in freezes if f.status == "ACTIVE"}
        return {
            "id": case.id,
            "city_case_id": case.city_case_id,
            "status": case.status,
            "message": case.context.get("message", {}).get("text"),
            "progress": case_progress(case),
            "timeline": timeline(case, steps),
            "accounts": list(case.context.get("accounts", {}).values()),
            "hops": [
                {
                    **{
                        k: getattr(h, k)
                        for k in ("id", "ref", "from_account", "from_bank", "to_account", "to_bank", "amount")
                    },
                    "status": "ACTIVE" if h.to_account in active else "TRACED",
                }
                for h in hops
            ],
            "linked_cases": await linked_cases(db, case),
            "cost": await case_cost(db, case.id),
            "freezes": [
                {
                    "id": f.city_freeze_id,
                    "account_id": f.account_id,
                    "amount": f.amount,
                    "status": f.status,
                    "kind": f.kind,
                    "basis": f.basis,
                }
                for f in freezes
            ],
        }


@router.get("/errors")
async def errors():
    async with Session() as db:
        rows = (await db.scalars(select(ErrorLog).order_by(ErrorLog.created_at.desc()).limit(200))).all()
        names = dict((await db.execute(select(Run.id, Run.city_run_id))).all())
        return [
            {
                "id": e.id,
                "run_uuid": e.run_uuid,
                "category": e.category,
                "run": names.get(e.run_uuid),
                "message": e.message,
                "created_at": e.created_at,
            }
            for e in rows
        ]
