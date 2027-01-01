import hashlib
import hmac
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException
from pydantic import Field, TypeAdapter
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.city_client import schemas
from app.config import settings
from app.db.models import Event, Run
from app.db.session import Session

router = APIRouter()
IncomingEvent = Annotated[
    schemas.BankJoined
    | schemas.RunStarted
    | schemas.Message
    | schemas.ActionResult
    | schemas.CallerUpdate
    | schemas.TransferSeen
    | schemas.FreezeLapsed
    | schemas.RuleChange
    | schemas.RunEnded
    | schemas.ConnectionCheck,
    Field(discriminator="kind"),
]
adapter = TypeAdapter(IncomingEvent)


async def persist_event(payload: dict, run_uuid=None):
    async with Session.begin() as db:
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": settings().source_env + payload["run_id"]},
        )
        source = settings().source_env
        source_filter = (Run.source_env == source) | Run.source_env.startswith(source + ":", autoescape=True)
        if not run_uuid and payload["kind"] == "BANK_JOINED":
            duplicate = await db.scalar(
                select(Event)
                .join(Run, Run.id == Event.run_uuid)
                .where(
                    source_filter,
                    Run.city_run_id == payload["run_id"],
                    Event.n == payload["n"],
                    Event.kind == "BANK_JOINED",
                    Event.payload["token"].as_string() == payload["token"],
                )
            )
            if duplicate and duplicate.payload == payload:
                return duplicate.run_uuid
        run = (
            await db.get(Run, run_uuid)
            if run_uuid
            else await db.scalar(
                select(Run)
                .where(source_filter, Run.city_run_id == payload["run_id"])
                .order_by(Run.created_at.desc())
                .limit(1)
            )
        )
        if run and not run_uuid:
            prior = await db.scalar(select(Event).where(Event.run_uuid == run.id, Event.n == payload["n"]))
            if prior and prior.payload == payload:
                return run.id
            if payload["kind"] == "BANK_JOINED" and (
                run.status == "ENDED" or prior and prior.payload != payload
            ):
                run.status = "ENDED"
                run = None
        if not run:
            run = Run(
                source_env=source
                + ":"
                + hashlib.sha256(str(payload.get("token", payload["at"])).encode()).hexdigest()[:20],
                city_run_id=payload["run_id"],
                starts_at=datetime.fromisoformat(payload.get("starts_at", payload["at"])),
                status="JOINING",
                last_event_n=0,
                clock={},
            )
            db.add(run)
            await db.flush()
        await db.execute(
            insert(Event)
            .values(
                run_uuid=run.id,
                n=payload["n"],
                kind=payload["kind"],
                payload=payload,
                status="PENDING",
                attempts=0,
            )
            .on_conflict_do_nothing(index_elements=["run_uuid", "n"])
        )
        return run.id


@router.post("/events")
async def webhook(event: IncomingEvent, authorization: str = Header(default="")):
    expected = settings().city_key.get_secret_value()
    if not expected or not hmac.compare_digest(authorization, f"Bearer {expected}"):
        raise HTTPException(401, "Invalid City bearer token")
    payload = event.model_dump(mode="json")
    if payload["kind"] != "CONNECTION_CHECK":
        await persist_event(payload)
    return {"ok": True}
