from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from app.agent.currency import cost_bdt, exchange_metadata
from app.api.auth import public_user, require_admin
from app.db.models import Case, ErrorLog, Freeze, LLMUsage, Run, User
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


@router.get("/overview")
async def overview():
    async with Session() as db:
        runs = (await db.scalars(select(Run).order_by(Run.created_at.desc()).limit(50))).all()
        cases = (await db.scalars(select(Case).order_by(Case.created_at.desc()).limit(200))).all()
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
                {"id": c.id, "city_case_id": c.city_case_id, "bank": c.bank, "status": c.status}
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


@router.get("/errors")
async def errors():
    async with Session() as db:
        rows = (await db.scalars(select(ErrorLog).order_by(ErrorLog.created_at.desc()).limit(200))).all()
        return [
            {
                "id": e.id,
                "run_uuid": e.run_uuid,
                "category": e.category,
                "message": e.message,
                "created_at": e.created_at,
            }
            for e in rows
        ]
