import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.encoders import jsonable_encoder

from app.api import replay
from app.db.models import Action, Case, CaseStep, Event, Freeze, Run, TransferGraph
from app.db.session import Session, engine

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
CITY = datetime.fromisoformat("2027-01-01T22:00:00+06:00")


async def test_replay_separates_what_was_known_then_from_later_and_hides_other_banks(rule_store, monkeypatch):
    async def rules(_):
        return rule_store, []

    monkeypatch.setattr(replay, "get_rules", rules)
    real = datetime.now(UTC)

    def city(minute):
        return (CITY + timedelta(minutes=minute)).isoformat()

    def ours(minute):  # one city minute is nine real seconds
        return real + timedelta(seconds=9 * minute)

    victim, mule, far = "BC-7001", "NB-7002", "DW-7003"
    async with Session() as db:
        run = Run(source_env="pytest", city_run_id=str(uuid.uuid4()), starts_at=real, status="ENDED", last_event_n=3)
        run.clock = {"seconds_per_minute": 9}
        db.add(run)
        await db.flush()
        case = Case(
            run_uuid=run.id,
            message_id="MSG-1",
            bank="BCB",
            status="RECOVERED",
            created_at=ours(10),
            context={
                "message": {
                    "bank": "BCB",
                    "text": "My money is gone",
                    "customer": {"name": "Test Victim", "accounts": [victim]},
                },
                "accounts": {
                    victim: {"bank": "BCB", "owner": "Test Victim", "type": "SALARY"},
                    mule: {"bank": "NEON", "owner": "Secret Person", "type": "STUDENT"},
                    far: {"bank": "DOEL", "owner": "Hidden Person", "type": "PERSONAL"},
                },
            },
        )
        db.add(case)
        await db.flush()
        for n, kind, minute, payload in [
            (1, "RUN_STARTED", 0, {}),
            (2, "MESSAGE", 10, {"id": "MSG-1"}),
            (3, "ACTION_RESULT", 15, {"action_id": "A-1"}),
            (4, "ACTION_RESULT", 21, {"action_id": "A-2"}),
        ]:
            db.add(Event(run_uuid=run.id, n=n, kind=kind, created_at=ours(minute), payload={"at": city(minute), **payload}))
        for ref, source, source_bank, target, target_bank, minute in [
            ("TX-1", victim, "BCB", mule, "NEON", 2),
            ("TX-2", mule, "NEON", far, "DOEL", 4),
        ]:
            db.add(
                TransferGraph(
                    case_uuid=case.id, ref=ref, from_account=source, from_bank=source_bank, to_account=target,
                    to_bank=target_bank, amount=5000, data={"at": city(minute)}, created_at=ours(11),
                )
            )  # fmt: skip
        db.add(Freeze(run_uuid=run.id, case_uuid=case.id, city_freeze_id="FZ-1", account_id=mule, bank="NEON", amount=5000,
                      basis="NB-C14", kind="TEMPORARY", status="ACTIVE"))  # fmt: skip
        for action_id, minute, payload, result in [
            ("A-1", 12, {"type": "ASK_CALLER", "info": "HOW_IT_HAPPENED"},
             {"status": "AVAILABLE", "evidence_id": "ST-1", "text": "A caller took my code"}),
            ("A-2", 16, {"type": "REQUEST_FREEZE", "account_id": mule, "amount": 5000, "basis": "NB-C14",
                         "evidence": ["TX-1", "ST-1"]},
             {"status": "ACCEPTED", "freeze_id": "FZ-1", "kind": "TEMPORARY"}),
        ]:  # fmt: skip
            db.add(Action(run_uuid=run.id, case_uuid=case.id, idempotency_key=action_id, city_action_id=action_id,
                          payload=payload, result=result, created_at=ours(minute)))  # fmt: skip
        db.add(CaseStep(case_uuid=case.id, kind="DECISION", created_at=ours(11),
                        summary=f"{mule} of Secret Person took the money", data={}))  # fmt: skip
        await db.flush()
        full = jsonable_encoder(await replay.build_replay(db, case))
        officer = json.dumps(jsonable_encoder(await replay.build_replay(db, case, "BCB")))
        await db.rollback()
    await engine.dispose()

    known = {e["id"]: datetime.fromisoformat(e["known_at"]) for e in full["evidence"]}
    hold = full["holds"][0]
    asked = datetime.fromisoformat(hold["asked_at"])
    assert known["TX-1"] < known["ST-1"] == CITY + timedelta(minutes=15) < asked
    assert datetime.fromisoformat(full["hops"][0]["at"]) < known["TX-1"]  # it happened before we could know
    assert [s["state"] for s in hold["states"]] == ["TEMPORARY"]
    assert [n["depth"] for n in full["nodes"]] == [0, 1, 2]
    moments = [m["at"] for m in full["moments"]]
    assert moments == sorted(moments)
    for secret in (mule, far, "Secret Person", "Hidden Person"):
        assert secret not in officer
    assert victim in officer and "NEON account 1" in officer
