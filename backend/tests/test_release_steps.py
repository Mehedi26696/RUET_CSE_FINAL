import pytest

from app.agent.release import prepare_release
from app.rules.engine import RuleViolation

CONTEXT = {
    "accounts": {"NB-1": {"freezes": [{"freeze_id": "FZ-1"}]}, "BC-2": {}},
    "frozen_money": [{"freeze_id": "FZ-1", "payment": {"ref": "TX-1"}}],
    "evidence": ["NB-1", "BC-2", "TX-1", "ST-4"],
}
WANT = {"type": "RELEASE_FREEZE", "freeze_id": "FZ-1", "evidence": ["TX-1", "MSG-9"]}


NEW = {**CONTEXT, "evidence": ["NB-1", "BC-2", "TX-1"]}


def question(state, **result):
    payload = {"type": "ASK_CALLER", "info": "SOURCE_OF_MONEY"}
    return {"payload": payload, "status": state, "result": result or None}


def test_the_owner_is_asked_before_any_release():
    assert prepare_release(WANT, NEW, [], "MSG-9") == {
        "type": "ASK_CALLER", "info": "SOURCE_OF_MONEY", "message_id": "MSG-9",
    }  # fmt: skip
    assert prepare_release(WANT, CONTEXT, [question("PENDING")], "MSG-9") is None


def test_the_answer_becomes_evidence_and_unknown_evidence_is_dropped():
    answered = question("DONE", status="AVAILABLE", evidence_id="ST-4")
    assert prepare_release(WANT, CONTEXT, [answered], "MSG-9")["evidence"] == ["TX-1", "NB-1", "ST-4"]


def test_no_answer_means_no_release():
    with pytest.raises(RuleViolation, match="RELEASE_REFUSED"):
        prepare_release(WANT, CONTEXT, [question("DONE", status="NONE")], "MSG-9")
