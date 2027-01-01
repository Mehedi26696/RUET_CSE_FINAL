import json
import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import delete, select

from app.agent.graph import investigate, investigate_step
from app.agent.release import CHECK
from app.db.models import Case, CaseStep, Freeze, Run
from app.db.session import Session, engine
from app.rules.engine import RuleViolation


async def test_finished_run_stops_investigation_without_retrying(monkeypatch):
    async def investigate_step(state):
        request = httpx.Request("POST", "http://runner/v1/runs/R-fixture/cases/K-fixture/close")
        httpx.Response(409, json={"error": "RUN_FINISHED"}, request=request).raise_for_status()

    monkeypatch.setattr("app.agent.graph.investigate_step", investigate_step)
    assert await investigate({"iteration": 0}) == {"iteration": 1, "done": True}


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
@pytest.mark.parametrize(
    "scenario",
    [
        "merchant_history",
        "financial_reply",
        "duplicate_lookup",
        "external_release",
        "malformed_plan",
        "same_decision",
    ],
)
async def test_investigation_guards(scenario, monkeypatch):
    run_id = str(uuid.uuid4())
    account_id = "NB-guard-fixture"
    account = {
        "account_id": account_id,
        "bank": "NEON",
        "type": "BUSINESS",
        "customer_id": "fixture-owner",
        "freezes": [
            {
                "freeze_id": "FZ-old-fixture",
                "account_id": account_id,
                "amount": 8000,
                "kind": "PERMANENT",
                "status": "ACTIVE",
                "basis": "NB-M03",
            }
        ],
    }
    context = {
        "message": {
            "bank": "NEON",
            "text": "Review this request",
            "attachments": [],
            "customer": {"id": "fixture-owner", "accounts": [account_id]},
        },
        "accounts": {account_id: account},
        "evidence": [account_id, "TX-fixture", "ST-fixture"],
        "transfers": {"TX-fixture": {"ref": "TX-fixture", "to_account": account_id, "amount": 8000}},
        "observations": {},
    }
    if scenario == "same_decision":
        context.update(
            stolen_refs=["TX-fixture"], verdicts={account_id: "SUSPECT"}, reported_refs=["TX-fixture"]
        )
        context.update(considered_refs=["TX-fixture"])

        async def finished(*_):
            return "FINISHED"

        monkeypatch.setattr("app.agent.casework.advance", finished)
    if scenario == "duplicate_lookup":
        context["lookup_events"] = {f"account:{account_id}": "1"}
        context["observations"] = {f"account:{account_id}": account}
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
        case = Case(run_uuid=run_id, message_id=run_id, bank="NEON", context=context)
        db.add(case)
        await db.flush()
        case_id = case.id
    plan = {
        "intent": "FRAUD_REPORT",
        "target_assessment": "SUSPECT",
        "operation": "action",
        "arguments": {
            "type": "REQUEST_FREEZE",
            "account_id": account_id,
            "amount": 8000,
            "basis": "NB-M03",
            "evidence": ["TX-fixture", account_id],
        },
        "summary": "Fixture plan",
        "unsure": False,
        "evidence_sufficient": True,
        "evidence_gap": "",
    }
    if scenario == "financial_reply":
        plan.update(
            intent="RELEASE_REQUEST",
            operation="reply",
            arguments={"message": "Where did this money come from?"},
            evidence_sufficient=False,
        )
    elif scenario == "same_decision":
        plan.update(
            operation="freeze_trail",
            arguments={"stolen_refs": ["TX-fixture"], "verdicts": {account_id: "SUSPECT"}},
        )
    elif scenario == "duplicate_lookup":
        plan.update(
            operation="account",
            arguments={"account_id": account_id},
            evidence_sufficient=False,
            evidence_gap="Account details requested again",
        )
    elif scenario == "external_release":
        plan.update(
            intent="RELEASE_REQUEST",
            target_assessment="NORMAL",
            arguments={
                "type": "RELEASE_FREEZE",
                "freeze_id": "FZ-old-fixture",
                "reason": "Bank records corroborate legitimate receipts",
                "evidence": [account_id, "ST-fixture"],
            },
        )
    elif scenario == "malformed_plan":
        plan.update(operation="wait", arguments={}, evidence_sufficient=False)

    class Model:
        async def ainvoke(self, messages, **kwargs):
            if messages[0].content == CHECK:
                return AIMessage(content='{"supported": true, "why": "The sender matches"}')
            if scenario == "malformed_plan":
                error = json.loads(messages[1].content)["context"].get("last_validation_error")
                if not error:
                    missing_fields = {"unsure", "evidence_sufficient"}
                    incomplete = {name: value for name, value in plan.items() if name not in missing_fields}
                    return AIMessage(content=json.dumps(incomplete))
                assert "unsure" in error and "evidence_sufficient" in error
            return AIMessage(content=json.dumps(plan))

    requests = []
    submissions = []

    async def request(method, path, **kwargs):
        requests.append(path)
        if "/freezes/" in path:
            return account["freezes"][0]
        return {"status": "RUNNING", "at": "2027-01-01T23:00:00+06:00"}

    async def submit(case_uuid, payload, operation):
        submissions.append(payload)
        return "A-fixture"

    monkeypatch.setattr("app.agent.graph.router", lambda role: Model())
    monkeypatch.setattr("app.agent.release.router", lambda role: Model())
    monkeypatch.setattr("app.agent.graph.city.request", request)
    monkeypatch.setattr("app.agent.graph.submit_action", submit)
    state = {
        "case_uuid": case_id,
        "event": {"kind": "MESSAGE", "n": 1, "at": "2027-01-01T23:00:00+06:00"},
        "iteration": 0,
        "done": False,
    }
    try:
        if scenario == "external_release":
            assert (await investigate_step(state))["done"]
            assert len(submissions) == 1 and submissions[0]["type"] == "RELEASE_FREEZE"
            async with Session() as db:
                freeze = await db.scalar(select(Freeze).where(Freeze.case_uuid == case_id))
                assert freeze.city_freeze_id == "FZ-old-fixture" and freeze.amount == 8000
        elif scenario == "malformed_plan":
            retry = await investigate(state)
            assert retry == {"iteration": 1, "done": False}
            assert (await investigate({**state, **retry}))["done"]
            assert not requests and not submissions
        else:
            expected = {
                "merchant_history": "CN-03",
                "financial_reply": "ASK_CALLER",
                "duplicate_lookup": "Already fetched",
                "same_decision": "already saved",
            }[scenario]
            with pytest.raises(RuleViolation, match=expected):
                await investigate_step(state)
            assert not submissions
            if scenario in ("financial_reply", "duplicate_lookup"):
                assert not requests
    finally:
        async with Session.begin() as db:
            await db.execute(delete(Freeze).where(Freeze.case_uuid == case_id))
            await db.execute(delete(CaseStep).where(CaseStep.case_uuid == case_id))
            await db.execute(delete(Case).where(Case.id == case_id))
            await db.execute(delete(Run).where(Run.id == run_id))
        await engine.dispose()
