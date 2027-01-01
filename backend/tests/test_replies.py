"""A bank's own notice reaches the caller, officers see the reasons, and a reviewed freeze keeps its case open."""

import json
import os
import uuid
from datetime import UTC, datetime

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import delete, select

from app.agent import casework
from app.agent.graph import checked_message, investigate_step, parse_plan
from app.api.portal import timeline
from app.db.models import Action, Case, CaseStep, Freeze, Notice, Run
from app.db.session import Session, engine
from app.rules.engine import RuleViolation
from app.workers import freeze_watcher

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
AT = "2027-01-01T23:00:00+06:00"


@pytest.fixture
async def make_case():
    run_id = str(uuid.uuid4())

    async def make(context):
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
            case = Case(run_uuid=run_id, message_id="MSG-1", bank="NEON", city_case_id="K-1", context=context)
            db.add(case)
            await db.flush()
            return case.id, run_id

    yield make
    async with Session.begin() as db:
        cases = select(Case.id).where(Case.run_uuid == run_id)
        for table in (CaseStep, Freeze, Action):
            await db.execute(delete(table).where(table.case_uuid.in_(cases)))
        await db.execute(delete(Case).where(Case.run_uuid == run_id))
        await db.execute(delete(Run).where(Run.id == run_id))
    await engine.dispose()


async def test_answer_from_a_new_portal_notice_is_sent_to_the_caller(make_case, monkeypatch):
    case_id, run_id = await make_case(
        {"message": {"bank": "NEON", "text": "When does the Hill Road branch open?", "customer": {"accounts": []}}}
    )
    async with Session.begin() as db:
        (await db.get(Case, case_id)).city_case_id = None
        notice = Notice(bank="NEON", text="From Monday the Hill Road branch opens at 11:30 AM.")
        other = Notice(bank="BCB", text="Another bank's notice.")
        db.add_all([notice, other])
        await db.flush()
        notices = [notice.id, other.id]
    answer = "From Monday the Hill Road branch opens at 11:30 AM."
    sent = []

    class Model:
        async def ainvoke(self, messages, **kwargs):
            seen = json.loads(messages[1].content)["context"]["notices"]
            assert answer in seen and "Another bank's notice." not in seen
            plan = {
                "intent": "GENERAL_INQUIRY",
                "target_assessment": "UNASSESSED",
                "operation": "reply",
                "arguments": {"message": answer},
                "summary": "Answered from the bank's notice",
                "unsure": False,
                "evidence_sufficient": True,
                "evidence_gap": "",
            }
            return AIMessage(content=json.dumps(plan))

    async def request(method, path, **kwargs):
        if path.endswith("/reply"):
            sent.append(kwargs["body"]["message"])
        return {"status": "RUNNING", "at": AT}

    monkeypatch.setattr("app.agent.graph.router", lambda role: Model())
    monkeypatch.setattr("app.agent.graph.city.request", request)
    try:
        event = {"kind": "MESSAGE", "n": 1, "at": AT}
        await investigate_step({"case_uuid": case_id, "event": event, "iteration": 0, "done": False})
        assert sent == [answer]
    finally:
        async with Session.begin() as db:
            await db.execute(delete(Notice).where(Notice.id.in_(notices)))


def test_officer_timeline_shows_reason_rule_evidence_and_doubt():
    case = Case(context={"message": {"bank": "BCB"}, "accounts": {"NB-900001": {"bank": "NEON", "owner": "B Other"}}})
    step = CaseStep(
        kind="DECISION",
        summary="The money in NB-900001 (B Other) does not fit its past",
        data={
            "operation": "action",
            "arguments": {"basis": "NB-M03", "evidence": ["TX-900001", "NB-900001"]},
            "evidence_gap": "The caller's statement is missing",
        },
    )
    shown = timeline(case, [step], "BCB")[0]
    assert "does not fit its past" in shown["summary"]
    assert shown["basis"] == ["NB-M03"] and "TX-900001" in shown["evidence"]
    assert shown["uncertain"] == "The caller's statement is missing"
    assert "NB-900001" not in str(shown) and "B Other" not in str(shown)


@pytest.mark.parametrize("status,expected", [("UNDER_REVIEW", "WORKING"), ("ACTIVE", "FINISHED")])
async def test_case_waits_while_a_freeze_is_under_review(status, expected, make_case, monkeypatch):
    account = {"account_id": "DW-900001", "bank": "DOEL", "balance": 30_500, "freezes": []}
    node = {"stolen_ref": "TX-900001", "trace": "TX-900001", "account": "DW-900001", "bank": "DOEL",
            "received": 30_000, "still_there": 30_000, "via": []}  # fmt: skip
    case_id, run_id = await make_case(
        {
            "message": {"bank": "NEON", "customer": {"accounts": []}},
            "money_trail": [node],
            "stolen_refs": ["TX-900001"],
            "verdicts": {"DW-900001": "SUSPECT"},
            "accounts": {"DW-900001": account},
            "transfers": {"TX-900001": {"ref": "TX-900001", "amount": 30_000, "to_account": "DW-900001"}},
            "evidence": ["TX-900001", "DW-900001", "ST-1"],
        }
    )
    async with Session.begin() as db:
        db.add(
            Freeze(
                run_uuid=run_id,
                case_uuid=case_id,
                city_freeze_id="FZ-1",
                account_id="DW-900001",
                bank="DOEL",
                amount=30_000,
                kind="PERMANENT",
                status=status,
                basis="DW-C11",
                evidence=["TX-900001"],
            )
        )

    async def now(run):
        return datetime.fromisoformat(AT)

    monkeypatch.setattr(casework, "city_now", now)
    assert await casework.advance(case_id, {"kind": "ACTION_RESULT"}) == expected


def test_action_results_read_as_sentences():
    request = {"type": "REQUEST_FREEZE", "account_id": "DW-900001", "amount": 35_000}
    text = casework.describe_result(request, {"status": "ACCEPTED", "freeze_id": "FZ-1"})
    assert text == "Freeze request for 35,000 Tk in DW-900001: accepted"


def test_a_reply_without_the_form_fields_is_still_used():
    plan = parse_plan('{"operation": "reply", "arguments": {"message": "We open at 10."}} {"extra": 1}')
    assert plan.operation == "reply" and plan.arguments["message"] == "We open at 10."
    with pytest.raises(ValueError):
        parse_plan('{"operation": "action", "arguments": {}}')


@pytest.mark.parametrize("minute,renews", [(25, False), (31, True)])
async def test_temporary_freeze_is_renewed_before_it_ends(minute, renews, make_case, monkeypatch, rule_store):
    account = {"account_id": "NB-900001", "bank": "NEON", "balance": 50_000}
    case_id, run_id = await make_case(
        {
            "message": {"bank": "NEON", "customer": {"accounts": []}},
            "stolen_refs": ["TX-900001"],
            "accounts": {"NB-900001": account},
            "evidence": ["TX-900001", "ST-1"],
        }
    )
    request = {"type": "REQUEST_FREEZE", "account_id": "NB-900001", "amount": 50_000, "basis": "NB-C14",
               "evidence": ["TX-900001", "NB-900001", "ST-1"]}  # fmt: skip
    async with Session.begin() as db:
        case = await db.get(Case, case_id)
        accepted = datetime.fromisoformat("2027-01-01T23:20:00+06:00")
        result = {"status": "ACCEPTED", "freeze_id": "FZ-1", "kind": "TEMPORARY"}
        freeze = casework.record_freeze(db, case, Action(payload=request), result, accepted)
        await db.flush()
        freeze_id = freeze.id
    sent = []

    async def submit(case_uuid, body, operation):
        sent.append(body)

    async def rules(run_uuid):
        return rule_store, []

    monkeypatch.setattr(freeze_watcher, "submit_action", submit)
    monkeypatch.setattr(freeze_watcher, "get_rules", rules)
    await freeze_watcher.tend_freeze(freeze_id, datetime.fromisoformat(f"2027-01-01T23:{minute}:00+06:00"))
    assert ("REQUEST_FREEZE" in [b["type"] for b in sent]) == renews
    assert {"type": "ASK_CALLER", "info": "POLICE_REPORT"} in sent


def test_an_owner_hears_their_own_balance_and_nobody_elses():
    context = {
        "message": {"bank": "DOEL", "text": "How much do I have?", "customer": {"name": "A", "accounts": ["DW-900001"]}},
        "accounts": {"DW-900001": {"balance": 3_650}, "DW-900002": {"balance": 7_777, "owner": "B Other"}},
    }
    state = {"event": {"kind": "MESSAGE", "at": AT}}
    answer = "You have 3,650 Tk in your wallet now."
    assert checked_message(answer, context, [], state) == answer
    with pytest.raises(RuleViolation):
        checked_message("There is 7,777 Tk in that other wallet now.", context, [], state)


def test_a_question_to_the_caller_always_names_what_is_missing():
    from app.agent.graph import Plan, name_what_is_missing

    plan = Plan(
        intent="RELEASE_REQUEST",
        operation="action",
        arguments={"type": "ASK_CALLER", "info": "SOURCE_OF_MONEY"},
        summary="Ask where the money came from",
        unsure=False,
        evidence_sufficient=True,
    )
    name_what_is_missing(plan)
    assert not plan.evidence_sufficient
    assert plan.evidence_gap == "Source of money"
