"""A thief's money is never released, whatever the AI writes."""

import os
import uuid
from datetime import UTC, datetime

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import delete

from app.agent import release
from app.db.models import Case, Freeze, Run
from app.db.session import Session, engine
from app.rules.engine import RuleViolation

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
OWNER = {
    "message": {"text": "This is my salary", "customer": {"accounts": ["BC-900001"]}},
    "frozen_money": [{"freeze_id": "FZ-1", "payment": {"ref": "TX-900001"}}],
}
NODE = {"stolen_ref": "TX-900001", "trace": "TX-900001", "account": "BC-900001", "still_there": 0}
THEFT = {"stolen_refs": ["TX-900001"], "verdicts": {"BC-900001": "SUSPECT"}, "money_trail": [NODE]}


@pytest.mark.parametrize(
    "theft,we_froze_it,answer,released",
    [
        (THEFT, True, '{"supported": true}', False),
        (THEFT, False, '{"supported": true}', False),
        ({"reported_refs": ["TX-900001"]}, False, '{"supported": true}', False),
        ({}, False, '{"supported": false, "why": "Another person sent it"}', False),
        ({}, False, '{"supported": "Refused"}', False),
        ({}, False, "no json", False),
        ({}, False, '{"supported": true, "why": "The employer sent it"}', True),
        ({**THEFT, "verdicts": {"BC-900001": "HONEST_SHOP"}}, False, '{"supported": true}', True),
    ],
)
async def test_release_needs_both_locks(theft, we_froze_it, answer, released, monkeypatch):
    class Model:
        async def ainvoke(self, messages, **kwargs):
            return AIMessage(content=answer)

    monkeypatch.setattr(release, "router", lambda role: Model())
    run_id = str(uuid.uuid4())
    try:
        async with Session() as db:
            run = Run(id=run_id, source_env="pytest", city_run_id=run_id, starts_at=datetime.now(UTC),
                      status="RUNNING", last_event_n=0)  # fmt: skip
            db.add(run)
            await db.flush()
            victim = Case(run_uuid=run_id, message_id="MSG-1", bank="BCB", context=theft)
            owner = Case(run_uuid=run_id, message_id="MSG-2", bank="BCB", context=OWNER)
            db.add_all([victim, owner])
            await db.flush()
            if we_froze_it:
                db.add(Freeze(run_uuid=run_id, case_uuid=victim.id, city_freeze_id="FZ-1", account_id="BC-900001",
                              bank="BCB", amount=100, kind="PERMANENT", basis="BC-M04"))  # fmt: skip
            await db.commit()
            call = release.guard_release(db, run, owner, OWNER, "BC-900001", "FZ-1")
            if released:
                assert (await call)["supported"] is True
            else:
                with pytest.raises(RuleViolation, match="RELEASE_REFUSED"):
                    await call
    finally:
        async with Session.begin() as db:
            for table in (Freeze, Case):
                await db.execute(delete(table).where(table.run_uuid == run_id))
            await db.execute(delete(Run).where(Run.id == run_id))
        await engine.dispose()
