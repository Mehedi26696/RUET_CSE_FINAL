"""The money rules, with invented accounts. No AI, city or database."""

import json
from datetime import datetime

import pytest

from app.agent.cost_tracker import call_cost, is_peak
from app.agent.money import (
    describe_frozen,
    first_time_payments,
    frozen_payments,
    onward,
    outcome,
    plan_freezes,
    trace_money,
)
from app.agent.text import amounts_in, is_police_report, mask_for_bank, reply_problem
from app.rules.engine import RuleStore, RuleViolation
from app.rules.policy import compile_policy, freeze_routes

NOW = datetime.fromisoformat("2027-01-01T23:10:00+06:00")


def row(ref, at, direction, amount, other, **extra):
    bank = {"NB": "NEON", "DW": "DOEL", "CA": "CASH"}.get(other[:2], "BCB")
    return {"ref": ref, "at": f"2027-01-01T{at}:00+06:00", "dir": direction, "amount": amount,
            "other_bank": bank, "other": other, **extra}  # fmt: skip


def context(nodes, verdict="SUSPECT", evidence=(), balance=90_000, **extra):
    accounts = {n["account"]: {"account_id": n["account"], "bank": n["bank"], "balance": balance} for n in nodes}
    return {
        "money_trail": nodes,
        "stolen_refs": ["TX-900001"],
        "verdicts": {n["account"]: verdict for n in nodes},
        "accounts": accounts,
        "transfers": {"TX-900001": {"ref": "TX-900001", "amount": sum(n["still_there"] for n in nodes)}},
        "evidence": ["TX-900001", *evidence],
        **extra,
    }


def node(account, bank, amount, via=()):
    return {"stolen_ref": "TX-900001", "trace": "TX-900001", "account": account, "bank": bank,
            "received": amount, "still_there": amount, "via": list(via)}  # fmt: skip


def plan(rule_store, facts, *, actions=(), freezes=(), now=NOW, changes=()):
    return plan_freezes(
        context=facts,
        routes_for=lambda bank: freeze_routes(rule_store, bank, now, changes),
        freezes=list(freezes),
        actions=list(actions),
        now=now,
    )


def done(payload, **result):
    return {"payload": payload, "status": "DONE", "result": result}


async def test_money_is_followed_through_a_split():
    payments = {
        "TX-900001": ("BC-900001", "BCB", 60_000, "23:01"),
        "TX-900002": ("NB-900002", "NEON", 40_000, "23:03"),
        "TX-900003": ("DW-900003", "DOEL", 20_000, "23:04"),
    }
    histories = {
        "BC-900001": [
            row("TX-900003", "23:04", "OUT", 20_000, "DW-900003"),
            row("TX-900002", "23:03", "OUT", 40_000, "NB-900002"),
            row("TX-900001", "23:01", "IN", 60_000, "BC-900000"),
        ],
        "NB-900002": [row("TX-900009", "23:08", "OUT", 300, "BC-900044")],
        "DW-900003": [],
    }
    balances = {"BC-900001": 4_000, "NB-900002": 48_000, "DW-900003": 21_000}

    async def get(path):
        name = path.split("/")[2]
        if path.startswith("/transfers/"):
            account, bank, amount, at = payments[name]
            return {"ref": name, "at": f"2027-01-01T{at}:00+06:00", "amount": amount, "to_account": account,
                    "to_bank": bank, "from_account": "BC-900000", "from_bank": "BCB"}  # fmt: skip
        if path.endswith("/transfers"):
            return {"transfers": histories[name]}
        return {"account_id": name, "bank": "BCB", "balance": balances[name], "freezes": []}

    found = await trace_money(get, "TX-900001", set())
    assert {n["account"]: n["still_there"] for n in found["nodes"]} == {
        "BC-900001": 0,
        "NB-900002": 40_000,
        "DW-900003": 20_000,
    }


def test_money_that_passed_through_a_rich_account_is_followed():
    rows = [row("TX-900002", "23:04", "OUT", 25_000, "DW-900003")]
    carried = onward(25_000, "2027-01-01T23:02:00+06:00", rows, available=200_000)
    assert [(r["ref"], part) for r, part in carried] == [("TX-900002", 25_000)]


def test_small_daily_payments_are_not_followed():
    rows = [row("TX-900002", "23:04", "OUT", 400, "DW-900003")]
    assert onward(25_000, "2027-01-01T23:02:00+06:00", rows, available=200_000) == []


def test_bcb_asks_for_approval_then_sends_one_request(rule_store):
    facts = context([node("BC-900001", "BCB", 130_000)], balance=130_500)
    first = plan(rule_store, facts)["submit"]
    assert [b["type"] for b in first] == ["ESCALATE"]
    approval = done(first[0], status="APPROVED", evidence_id="AP-7")
    second = plan(rule_store, facts, actions=[approval])["submit"]
    assert len(second) == 1 and second[0]["amount"] == 130_000 and "AP-7" in second[0]["evidence"]
    sent = done(second[0], status="ACCEPTED", freeze_id="FZ-1")
    assert not plan(rule_store, facts, actions=[approval, sent])["submit"]


def test_doel_splits_and_neon_needs_a_statement(rule_store):
    doel = plan(rule_store, context([node("DW-900001", "DOEL", 120_000)], balance=121_000))["submit"]
    assert [b["amount"] for b in doel] == [50_000, 50_000, 20_000]
    facts = context([node("NB-900001", "NEON", 50_000)])
    assert plan(rule_store, facts)["submit"] == [{"type": "ASK_CALLER", "info": "HOW_IT_HAPPENED"}]
    facts["evidence"].append("ST-4")
    asked = plan(rule_store, facts)["submit"]
    assert asked[0]["basis"] == "NB-C14" and "ST-4" in asked[0]["evidence"]
    assert asked[1] == {"type": "ASK_CALLER", "info": "POLICE_REPORT"}
    small = plan(rule_store, context([node("NB-900001", "NEON", 25_000)]))["submit"]
    assert small[0]["basis"] == "NB-M03"


def test_old_harbour_uses_the_night_desk_only_at_night(rule_store):
    facts = context([node("OH-900001", "OHB", 25_000)])
    assert "channel" not in plan(rule_store, facts)["submit"][0]
    late = datetime.fromisoformat("2027-01-01T23:30:00+06:00")
    body = plan(rule_store, facts, now=late)["submit"][0]
    assert body["channel"] == "NIGHT" and "OH-900001" in body["evidence"]


def test_honest_shop_and_what_it_spent_are_left_alone(rule_store):
    shop, supplier = node("BC-900001", "BCB", 9_000), node("DW-900002", "DOEL", 9_000, via=["BC-900001"])
    facts = context([shop, supplier])
    facts["verdicts"] = {"BC-900001": "HONEST_SHOP", "DW-900002": "SUSPECT"}
    assert not plan(rule_store, facts)["submit"]


def test_an_account_without_a_verdict_goes_back_to_the_ai(rule_store):
    facts = context([node("DW-900001", "DOEL", 9_000)])
    facts["verdicts"] = {}
    result = plan(rule_store, facts)
    assert result["unknown"] == ["DW-900001"] and not result["submit"]


def test_money_held_by_others_or_already_by_us_is_not_requested_again(rule_store):
    facts = context([node("DW-900001", "DOEL", 30_000)], balance=31_000)
    ours = {"id": "FZ-1", "account_id": "DW-900001", "amount": 30_000, "kind": "PERMANENT", "status": "ACTIVE"}
    assert not plan(rule_store, facts, freezes=[ours])["submit"]
    facts["accounts"]["DW-900001"]["freezes"] = [{"freeze_id": "FZ-9", "amount": 31_000, "status": "ACTIVE"}]
    assert not plan(rule_store, facts)["submit"]


BANGLA_RULE = {
    "id": "DW-C77",
    "issuer": "DOEL",
    "title": "সার্কুলার ৭৭",
    "effective": "2027-01-01",
    "replaces": "DW-C11",
    "body": "১. প্রতিটি ফ্রিজের অনুরোধে **trace** এবং **অভিযোগকারীর বক্তব্য** লাগবে।\n\n"
    "২. এক অনুরোধে সর্বোচ্চ **৪০,০০০ টাকা**।",
}


def test_bangla_rule_change_is_used_at_once(rule_store):
    policy = compile_policy(BANGLA_RULE)
    assert policy.limit == 40_000 and policy.statement
    change = {"withdrawn": "DW-C11", "document": BANGLA_RULE}
    facts = context([node("DW-900001", "DOEL", 60_000)], evidence=["ST-2"])
    sent = plan(rule_store, facts, changes=[change])["submit"]
    assert [(b["basis"], b["amount"]) for b in sent] == [("DW-C77", 40_000), ("DW-C77", 20_000)]


def test_rules_read_from_the_banks_own_text_match_the_built_in_ones(rule_store):
    docs = {d["id"]: d for d in rule_store.documents}
    assert compile_policy(docs["BC-M04"]).approval_above == 100_000
    assert compile_policy(docs["DW-C11"]).limit == 50_000
    assert compile_policy(docs["NB-M03"]).police_above == 25_000
    assert compile_policy(docs["NB-C14"]).confirm_police_above == 25_000
    assert compile_policy(docs["OH-M05"]).account_check
    with pytest.raises(RuleViolation):
        compile_policy({"id": "XX-1", "body": "Branches open at 10."})


def test_empty_store_allows_nothing():
    assert freeze_routes(RuleStore([]), "BCB", NOW) == []


def test_amounts_in_three_ways_of_writing():
    assert 85_000 in amounts_in("85 hajar taka")
    assert 130_000 in amounts_in("1 lakh 30 hajar")
    assert 130_000 in amounts_in("১,৩০,০০০ টাকা")


def test_only_a_matching_police_report_counts():
    report = "City Police. General Diary (GD) copy. Transaction TX-900001. Amount Tk 85,000"
    assert is_police_report(report, "TX-900001", 85_000)
    assert not is_police_report(report, "TX-900001", 58_000)
    assert not is_police_report(report, "TX-900002", 85_000)
    assert not is_police_report("SMS: Tk 85,000 sent. TrxID TX-900001", "TX-900001", 85_000)


def test_private_details_never_reach_a_caller():
    facts = {
        "message": {"text": "Amar 20 hajar taka gese", "customer": {"name": "A Caller", "accounts": ["BC-900000"]}},
        "accounts": {"NB-900001": {"owner": "B Stranger", "bank": "NEON"}},
    }
    good = "We traced your payment and asked the bank to hold 20,000 Tk. Never share your PIN."
    assert reply_problem(good, facts, []) is None
    for bad in ("It went to NB-900001, please wait.", "B Stranger has the money, please wait.",
                "The account now has 73,210 Tk in it."):  # fmt: skip
        assert reply_problem(bad, facts, [])


def test_officer_does_not_see_other_banks_details():
    facts = {"message": {"bank": "BCB", "customer": {"name": "A Caller"}},
             "accounts": {"NB-900001": {"owner": "B Stranger", "bank": "NEON"}}}  # fmt: skip
    shown = mask_for_bank("BC-900000 paid NB-900001 (B Stranger)", facts, "BCB")
    assert "BC-900000" in shown and "NB-900001" not in shown and "Stranger" not in shown


def test_outcome_counts_only_permanent_freezes():
    facts = {"stolen_refs": ["TX-1"], "transfers": {"TX-1": {"amount": 100}}}
    held = {"amount": 100, "status": "ACTIVE", "kind": "PERMANENT"}
    assert outcome(facts, [held])[0] == "RECOVERED"
    assert outcome(facts, [{**held, "amount": 40}])[0] == "PARTIAL"
    assert outcome(facts, [{**held, "kind": "TEMPORARY"}])[0] == "LOST"


def test_first_time_payments_of_tonight():
    rows = [row("TX-3", "23:05", "OUT", 9_000, "NB-900009"), row("TX-2", "23:01", "OUT", 800, "DW-900002"),
            {**row("TX-1", "10:00", "OUT", 700, "DW-900002"), "at": "2026-12-01T10:00:00+06:00"}]  # fmt: skip
    assert first_time_payments(rows, "2027-01-01T18:00:00+06:00") == ["TX-3"]


def test_cost_uses_cache_and_off_peak_prices():
    rates = json.loads('{"input":0.3,"cached_input":0.006,"output":1.2,"off_peak":0.5}')
    peak, holiday = datetime(2027, 1, 4, 7), datetime(2027, 1, 1, 7)
    assert is_peak(peak) and not is_peak(holiday)
    assert call_cost(rates, 1_000_000, 0, 0, peak) == pytest.approx(0.3)
    assert call_cost(rates, 1_000_000, 1_000_000, 0, holiday) == pytest.approx(0.003)


def test_a_frozen_payment_is_shown_with_who_sent_it():
    rows = [
        row("TX-4", "20:10", "IN", 28_000, "BC-900002"),
        {**row("TX-3", "10:00", "IN", 16_000, "BC-900001", memo="salary"), "at": "2026-12-01T10:00:00+06:00"},
    ]
    found = frozen_payments(rows, 28_000)
    assert [r["ref"] for r in found] == ["TX-4"]
    payer = {"owner": "A Person", "type": "PERSONAL", "opened": "2019-01-01", "phone": "017"}
    shown = describe_frozen({"freeze_id": "FZ-1", "amount": 28_000}, found[0], payer, rows)
    assert shown["sent_by"] == {"account": "BC-900002", "owner": "A Person", "type": "PERSONAL", "opened": "2019-01-01"}
    assert shown["earlier_payments_from_this_sender"]["times"] == 0
    assert [r["ref"] for r in frozen_payments(rows, 10_000)] == ["TX-4"]
