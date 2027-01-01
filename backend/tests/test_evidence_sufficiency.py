import json
import os
import uuid
from datetime import UTC, datetime

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import delete, select

from app.agent.graph import investigate_step
from app.db.models import Case, CaseStep, Run
from app.db.session import Session, engine


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
async def test_sufficient_evidence_skips_surplus_files(monkeypatch):
    """A valid freeze must not wait for 20 surplus caller PDFs or any OCR."""
    run_id = str(uuid.uuid4())
    account = {"account_id": "BC-suspect", "bank": "BCB", "type": "PERSONAL", "freezes": []}
    transfer = {
        "ref": "TX-observed",
        "amount": 20000,
        "from_account": "BC-victim",
        "from_bank": "BCB",
        "to_account": "BC-suspect",
        "to_bank": "BCB",
    }
    async with Session.begin() as db:
        run = Run(
            id=run_id,
            source_env="pytest",
            city_run_id=run_id,
            starts_at=datetime.now(UTC),
            status="RUNNING",
            last_event_n=0,
        )
        db.add(run)
        await db.flush()
        case = Case(
            run_uuid=run_id,
            message_id="MSG-test",
            bank="BCB",
            context={
                "message": {
                    "customer": {"id": "victim"},
                    "attachments": [{"id": f"F-extra-{i}"} for i in range(20)],
                },
                "accounts": {"BC-suspect": account},
                "transfers": {"TX-observed": transfer},
                "evidence": ["TX-observed", "BC-suspect"],
            },
        )
        db.add(case)
        await db.flush()
        case_id = case.id
    calls = []

    class Model:
        async def ainvoke(self, *args, **kwargs):
            return AIMessage(
                content=json.dumps(
                    {
                        "intent": "FRAUD_REPORT",
                        "target_assessment": "SUSPECT",
                        "operation": "action",
                        "arguments": {
                            "type": "REQUEST_FREEZE",
                            "account_id": "BC-suspect",
                            "amount": 20000,
                            "basis": "BC-M04",
                            "evidence": ["TX-observed"],
                        },
                        "summary": "Verified stolen transfer reaches suspect; bank trace requirement is satisfied.",
                        "unsure": False,
                        "evidence_sufficient": True,
                        "evidence_gap": "",
                    }
                )
            )

    async def request(method, path, **kwargs):
        calls.append(path)
        assert "/files/" not in path
        return {"status": "RUNNING", "at": "2027-01-01T23:00:00+06:00"}

    async def submit(case_uuid, payload, operation):
        calls.append(payload["type"])
        return "A-submitted"

    async def forbidden_ocr(*args, **kwargs):
        raise AssertionError("Surplus evidence must never be OCRed")

    monkeypatch.setattr("app.agent.graph.router", lambda role: Model())
    monkeypatch.setattr("app.agent.graph.city.request", request)
    monkeypatch.setattr("app.agent.graph.submit_action", submit)
    monkeypatch.setattr("app.agent.graph.extract", forbidden_ocr)
    try:
        result = await investigate_step(
            {
                "case_uuid": case_id,
                "event": {"kind": "MESSAGE", "n": 1, "at": "2027-01-01T23:00:00+06:00"},
                "iteration": 0,
                "done": False,
            }
        )
        assert result["done"] is True
        assert calls[-1] == "REQUEST_FREEZE" and len(calls) == 2
        async with Session() as db:
            record = await db.scalar(
                select(CaseStep).where(CaseStep.case_uuid == case_id, CaseStep.kind == "EVIDENCE_SUFFICIENT")
            )
            assert len(record.data["unread_attachments"]) == 20
    finally:
        async with Session.begin() as db:
            await db.execute(delete(CaseStep).where(CaseStep.case_uuid == case_id))
            await db.execute(delete(Case).where(Case.id == case_id))
            await db.execute(delete(Run).where(Run.id == run_id))
        await engine.dispose()
