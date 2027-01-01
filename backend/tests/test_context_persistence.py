import json
import os
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import delete

from app.agent.graph import investigate_step
from app.db.models import Action, Case, CaseStep, Freeze, Run
from app.db.session import Session, engine
from app.events.dispatcher import handle


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
async def test_lookup_evidence_survives_node_commit_and_next_invocation(monkeypatch):
    run_id = str(uuid.uuid4())
    account_id = "NB-persistence-test"
    async with Session.begin() as db:
        db.add(
            Run(
                id=run_id,
                source_env="pytest",
                city_run_id=run_id,
                starts_at=datetime.now(UTC),
                status="RUNNING",
                last_event_n=0,
            )
        )
        await db.flush()
        case = Case(
            run_uuid=run_id,
            message_id=run_id,
            bank="NEON",
            context={
                "message": {"text": "Investigate reported transfer", "attachments": None},
                "updates": [{"attachments": None}, {"attachments": [{"id": "F-update"}]}],
                "results": {"A-fixture": {"result": {"attachments": None}}},
                "evidence": [],
                "accounts": {},
                "transfers": {},
            },
        )
        db.add(case)
        await db.flush()
        case_id = case.id
    seen = []

    class Model:
        async def ainvoke(self, messages, **kwargs):
            context = json.loads(messages[1].content)["context"]
            seen.append(context)
            found = account_id in context.get("accounts", {})
            return AIMessage(
                content=json.dumps(
                    {
                        "intent": "FRAUD_REPORT",
                        "operation": "wait" if found else "account",
                        "arguments": {} if found else {"account_id": account_id},
                        "summary": "Account already collected" if found else "Need account record",
                        "unsure": False,
                        "evidence_sufficient": False,
                        "evidence_gap": "" if found else "Account record is missing",
                    }
                )
            )

    async def request(method, path, **kwargs):
        return {"account_id": account_id, "bank": "NEON", "type": "PERSONAL"}

    monkeypatch.setattr("app.agent.graph.router", lambda role: Model())
    monkeypatch.setattr("app.agent.graph.city.request", request)
    state = {
        "case_uuid": case_id,
        "event": {"kind": "MESSAGE", "n": 1, "at": "2027-01-01T23:00:00+06:00"},
        "iteration": 0,
        "done": False,
    }
    try:
        first = await investigate_step(state)
        async with Session() as db:
            persisted = await db.get(Case, case_id)
            assert persisted.context["accounts"][account_id]["bank"] == "NEON"
            assert account_id in persisted.context["evidence"]
            assert f"account:{account_id}" in persisted.context["observations"]
        second = await investigate_step({**state, **first})
        assert second["done"] is True
        assert len(seen) == 2 and account_id in seen[1]["evidence"]
        assert seen[0]["available_attachments"] == [{"id": "F-update"}]
    finally:
        async with Session.begin() as db:
            await db.execute(delete(CaseStep).where(CaseStep.case_uuid == case_id))
            await db.execute(delete(Case).where(Case.id == case_id))
            await db.execute(delete(Run).where(Run.id == run_id))
        await engine.dispose()


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
async def test_release_result_with_null_kind_preserves_freeze_kind(monkeypatch):
    run_id = str(uuid.uuid4())
    case_id = str(uuid.uuid4())
    action_id = str(uuid.uuid4())
    freeze_id = str(uuid.uuid4())
    async with Session.begin() as db:
        db.add(Run(id=run_id, source_env="pytest", city_run_id=run_id, starts_at=datetime.now(UTC)))
        await db.flush()
        db.add(Case(id=case_id, run_uuid=run_id, message_id="M-release", bank="NEON"))
        await db.flush()
        db.add_all([
            Action(
                id=action_id,
                run_uuid=run_id,
                case_uuid=case_id,
                idempotency_key="fixture-release",
                city_action_id="A-release",
                payload={"type": "RELEASE_FREEZE", "freeze_id": "FZ-release"},
                status="STARTED",
            ),
            Freeze(
                id=freeze_id,
                run_uuid=run_id,
                case_uuid=case_id,
                city_freeze_id="FZ-release",
                account_id="NB-release",
                bank="NEON",
                amount=8000,
                kind="PERMANENT",
                basis="NB-M03",
            ),
        ])

    invoke_case = AsyncMock()
    monkeypatch.setattr("app.events.dispatcher.invoke_case", invoke_case)
    result = {"status": "ACCEPTED", "freeze_id": "FZ-release", "kind": None}
    try:
        await handle(run_id, {"kind": "ACTION_RESULT", "action_id": "A-release", "result": result}, None)
        async with Session() as db:
            action = await db.get(Action, action_id)
            freeze = await db.get(Freeze, freeze_id)
            assert action.status == "DONE" and action.result == result
            assert freeze.status == "RELEASED" and freeze.kind == "PERMANENT"
        invoke_case.assert_awaited_once()
    finally:
        async with Session.begin() as db:
            await db.execute(delete(CaseStep).where(CaseStep.case_uuid == case_id))
            await db.execute(delete(Action).where(Action.id == action_id))
            await db.execute(delete(Freeze).where(Freeze.id == freeze_id))
            await db.execute(delete(Case).where(Case.id == case_id))
            await db.execute(delete(Run).where(Run.id == run_id))
        await engine.dispose()
