from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from app.agent.currency import cost_bdt, exchange_metadata
from app.api.auth import require_admin
from app.config import settings
from app.db.models import ErrorLog, Event, Freeze, LLMUsage, Run
from app.db.session import Session

router = APIRouter(prefix="/api/debug", dependencies=[Depends(require_admin)], tags=["Debug"])


@router.get("/config")
async def config():
    s = settings()
    return {
        "city_url": s.city_url,
        "source_env": s.source_env,
        "llm_provider": "DeepSeek",
        "model": s.deepseek_model,
        "llm_configured": bool(s.deepseek_api_key.get_secret_value()),
        "vision": s.deepseek_vision,
        "vision_model": s.deepseek_vision_model,
        "priced_models": list(s.model_pricing_per_1m),
    }


@router.get("/runs/{run_uuid}")
async def inspect_run(run_uuid: str):
    async with Session() as db:
        run = await db.get(Run, run_uuid)
        if not run:
            raise HTTPException(404, "Run not found")
        events = (await db.scalars(select(Event).where(Event.run_uuid == run.id).order_by(Event.n))).all()
        freezes = (await db.scalars(select(Freeze).where(Freeze.run_uuid == run.id))).all()
        spend = (
            await db.execute(
                select(
                    LLMUsage.model_name,
                    func.sum(LLMUsage.input_tokens),
                    func.sum(LLMUsage.output_tokens),
                    func.sum(LLMUsage.cost_usd),
                )
                .where(LLMUsage.run_uuid == run.id)
                .group_by(LLMUsage.model_name)
            )
        ).all()
        errors = (
            await db.scalars(
                select(ErrorLog)
                .where(ErrorLog.run_uuid == run.id)
                .order_by(ErrorLog.created_at.desc())
                .limit(30)
            )
        ).all()
        return {
            "run_uuid": run.id,
            **exchange_metadata(),
            "status": run.status,
            "last_event_n": run.last_event_n,
            "queue_depth": sum(e.status != "DONE" for e in events),
            "clock": run.clock,
            "events": [
                {"id": e.id, "n": e.n, "kind": e.kind, "status": e.status, "error": e.error} for e in events
            ],
            "freezes": [
                {"id": f.city_freeze_id, "status": f.status, "kind": f.kind, "expires_at": f.expires_at}
                for f in freezes
            ],
            "errors": [{"category": e.category, "message": e.message} for e in errors],
            "spend": [
                {
                    "model": m,
                    "input_tokens": i,
                    "output_tokens": o,
                    "cost_usd": float(v or 0),
                    "cost_bdt": cost_bdt(v),
                }
                for m, i, o, v in spend
            ],
        }


@router.post("/events/{event_id}/replay")
async def replay(event_id: str):
    async with Session.begin() as db:
        event = await db.get(Event, event_id)
        if not event:
            raise HTTPException(404, "Event not found")
        if event.status == "DONE":
            raise HTTPException(409, "Completed events cannot be replayed into external side effects")
        event.status, event.attempts = "PENDING", 0
        return {"ok": True}
