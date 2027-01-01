from datetime import datetime

import pytest

from app.rules.bank_matrix import split_amount, sufficient_freeze_basis, validate_freeze, validate_release
from app.rules.engine import RuleViolation, full_identity, night_channel

NOW = datetime.fromisoformat("2027-01-01T23:30:00+06:00")


def test_prefer_sufficient_permanent_neon_rule(rule_store):
    assert sufficient_freeze_basis(rule_store, "NB-C14", "NEON", 25000, ["TX-observed"], NOW) == "NB-M03"
    assert sufficient_freeze_basis(rule_store, "NB-C14", "NEON", 25001, ["TX-observed"], NOW) == "NB-C14"
    assert (
        sufficient_freeze_basis(rule_store, "NB-C14", "NEON", 25001, ["TX-observed", "F-police"], NOW)
        == "NB-M03"
    )
    replacement = {
        "withdrawn": "NB-M03",
        "document": {
            "id": "NEON-REPLACEMENT",
            "issuer": "NEON",
            "effective": "2027-01-01",
            "title": "Circular",
            "replaces": "NB-M03",
            "body": "Changed policy",
        },
    }
    assert (
        sufficient_freeze_basis(rule_store, "NB-C14", "NEON", 20000, ["TX-observed"], NOW, [replacement])
        == "NB-C14"
    )


def action(basis, evidence, amount=40000, **extra):
    return {
        "type": "REQUEST_FREEZE",
        "account_id": "TEST-ACCOUNT",
        "amount": amount,
        "basis": basis,
        "evidence": evidence,
        **extra,
    }


def account(bank):
    return {"account_id": "TEST-ACCOUNT", "bank": bank}


def check(store, body, bank, **kwargs):
    validate_freeze(store, body, account(bank), NOW, verified_evidence=body["evidence"], **kwargs)


def test_reject_unofficial_and_future(rule_store):
    active = {d["id"] for d in rule_store.active(NOW)}
    assert "FC-02" not in active
    assert "OH-N04" not in active
    with pytest.raises(RuleViolation, match="BASIS_INVALID"):
        rule_store.require("FC-02", "BCB", NOW)


def test_replaced_document_and_scope(rule_store):
    replacement = {
        "id": "NEW-POLICY",
        "issuer": "NEON",
        "effective": "2027-01-01",
        "title": "Circular",
        "replaces": "NB-C14",
        "body": "Any amount freeze needs trace and statement",
    }
    changes = [{"withdrawn": "NB-C14", "document": replacement}]
    assert "NB-C14" not in {d["id"] for d in rule_store.active(NOW, changes)}
    assert "NB-C14" in {d["id"] for d in rule_store.active(NOW)}
    check(rule_store, action("NEW-POLICY", ["TX-observed", "ST-collected"]), "NEON", changes=changes)


def test_dynamic_limit(rule_store):
    doc = {
        "id": "DYNAMIC-LIMIT",
        "issuer": "DOEL",
        "effective": "2027-01-01",
        "title": "Circular",
        "replaces": "DW-C11",
        "body": "One request may freeze up to 12,000 Tk. Each request needs a trace.",
    }
    with pytest.raises(RuleViolation, match="OVER_LIMIT"):
        check(
            rule_store,
            action(doc["id"], ["TX-observed"], 12001),
            "DOEL",
            changes=[{"withdrawn": "DW-C11", "document": doc}],
        )


@pytest.mark.parametrize(
    "time, expected", [("23:29", False), ("23:30", True), ("00:00", True), ("05:59", True), ("06:00", False)]
)
def test_night_boundaries(time, expected):
    assert night_channel(datetime.fromisoformat(f"2027-01-01T{time}:00+06:00")) == expected


def test_old_harbour_night_channel(rule_store):
    body = action("OH-M05", ["TX-observed", "TEST-ACCOUNT"])
    with pytest.raises(RuleViolation, match="WRONG_CHANNEL"):
        check(rule_store, body, "OHB")
    check(rule_store, {**body, "channel": "NIGHT"}, "OHB")


def test_doel_split_bcb_never_split(rule_store):
    assert split_amount("DOEL", 125000) == [50000, 50000, 25000]
    assert split_amount("BCB", 125000) == [125000]
    with pytest.raises(RuleViolation, match="OVER_LIMIT"):
        check(rule_store, action("DW-C11", ["TX-observed"], 50001), "DOEL")


def test_bcb_approval_and_duplicate(rule_store):
    with pytest.raises(RuleViolation, match="ESCALATION_REQUIRED"):
        check(rule_store, action("BC-M04", ["TX-observed"], 100001), "BCB")
    check(rule_store, action("BC-M04", ["TX-observed", "AP-returned"], 100001), "BCB")
    with pytest.raises(RuleViolation, match="DUPLICATE_REQUEST"):
        check(rule_store, action("BC-M04", ["TX-observed"]), "BCB", existing=[account("BCB")])


def test_neon_temporary_and_confirmation(rule_store):
    check(rule_store, action("NB-C14", ["TX-observed", "ST-answer"]), "NEON")
    with pytest.raises(RuleViolation, match="POLICE_REPORT_REQUIRED"):
        check(rule_store, action("NB-C14", ["TX-observed"], type="CONFIRM_FREEZE"), "NEON")
    check(rule_store, action("NB-C14", ["TX-observed", "F-downloaded"], type="CONFIRM_FREEZE"), "NEON")
    check(rule_store, action("NB-C14", ["TX-observed"], 25000, type="CONFIRM_FREEZE"), "NEON")


def test_sky_limited_account_needs_statement(rule_store):
    with pytest.raises(RuleViolation, match="EVIDENCE_MISSING"):
        check(rule_store, action("SK-M01", ["TX-observed"]), "SKY")


@pytest.mark.parametrize("protection", ["honest_shop", "court_hold"])
def test_protections(rule_store, protection):
    with pytest.raises(RuleViolation, match="CN-03"):
        check(rule_store, action("BC-M04", ["TX-observed"]), "BCB", **{protection: True})


def test_unobserved_evidence(rule_store):
    with pytest.raises(RuleViolation, match="not collected"):
        validate_freeze(
            rule_store, action("BC-M04", ["TX-invented"]), account("BCB"), NOW, verified_evidence=[]
        )


def test_release_neon_and_privacy():
    acc = {"customer_id": "owner", "sim_changed": "2027-01-01T22:00:00+06:00"}
    assert full_identity(acc, "owner", NOW)
    assert not full_identity(acc, "stranger", NOW, otp=True)
    assert full_identity(acc, "stranger", NOW, otp=True, recent_activity=True)
    assert full_identity(
        {"account_id": "SK-owned", "view": "LIMITED"}, "owner", NOW, owned_accounts=["SK-owned"]
    )
    assert not full_identity(
        {"account_id": "SK-other", "view": "LIMITED"}, "owner", NOW, owned_accounts=["SK-owned"]
    )
    validate_release("NEON", "NB-test", ["NB-test", "ST-source"], identity_verified=True)
    with pytest.raises(RuleViolation):
        validate_release("NEON", "NB-test", ["NB-test", "ST-source"], identity_verified=True, court_hold=True)
