from app.rules.engine import RuleStore, RuleViolation, night_channel


def sufficient_freeze_basis(store, proposed, bank, amount, evidence, now, changes=()):
    """Prefer an in-force permanent route when its collected evidence is sufficient."""
    active = {d["id"] for d in store.active(now, changes)}
    if bank == "NEON" and proposed == "NB-C14" and "NB-M03" in active:
        traced = any(e.startswith("TX-") for e in evidence)
        police = any(e.startswith("F-") for e in evidence)
        if traced and (amount <= 25000 or police):
            return "NB-M03"
    return proposed


def validate_freeze(
    store: RuleStore,
    action: dict,
    account: dict,
    now,
    *,
    changes=(),
    existing=(),
    honest_shop=False,
    court_hold=False,
    university_payment=False,
    verified_evidence=(),
):
    bank = account["bank"]
    basis = action["basis"]
    doc = store.require(basis, bank, now, changes)
    if basis == "DW-M02":
        raise RuleViolation("BASIS_INVALID: DW-C11 replaces section 1 of DW-M02")
    evidence = set(action["evidence"])
    if not evidence <= set(verified_evidence):
        raise RuleViolation("Evidence was not collected in this run")
    if honest_shop or court_hold:
        raise RuleViolation("CN-03 honest-shop protection / CN-04 court hold")
    amount = action.get("amount", 1)
    account_id = account["account_id"]

    def has(prefix):
        return any(e.startswith(prefix) for e in evidence)

    if amount <= 0 or not has("TX-"):
        raise RuleViolation("EVIDENCE_MISSING")
    canonical = {
        "BCB": {"BC-M04"},
        "DOEL": {"DW-C11"},
        "NEON": {"NB-M03", "NB-C14"},
        "OHB": {"OH-M05"},
        "SKY": {"SK-M01"},
    }
    if basis not in canonical[bank] or any(c["document"]["id"] == basis for c in changes):
        from app.rules.policy import compile_policy

        policy = compile_policy(doc)
        policy.validate(action, account, existing)
        return
    if bank == "BCB":
        if amount > 100000 and not has("AP-"):
            raise RuleViolation("ESCALATION_REQUIRED")
        if action["type"] == "REQUEST_FREEZE" and any(f["account_id"] == account_id for f in existing):
            raise RuleViolation("DUPLICATE_REQUEST")
    if bank == "DOEL" and amount > 50000:
        raise RuleViolation("OVER_LIMIT")
    if bank == "NEON":
        if account.get("type") == "STUDENT" and university_payment and now.date().isoformat() <= "2027-01-31":
            if any(d["id"] == "NB-C16" for d in store.active(now, changes)):
                raise RuleViolation("NB-C16: verify semester-fee monthly allowance before freezing")
        if basis == "NB-C14":
            if action["type"] == "CONFIRM_FREEZE":
                if amount > 25000 and not has("F-"):
                    raise RuleViolation("POLICE_REPORT_REQUIRED")
            elif not has("ST-"):
                raise RuleViolation("EVIDENCE_MISSING")
        if basis == "NB-M03" and amount > 25000 and not has("F-"):
            raise RuleViolation("POLICE_REPORT_REQUIRED")
    if bank == "OHB":
        if account_id not in evidence:
            raise RuleViolation("EVIDENCE_MISSING")
        if action["type"] == "REQUEST_FREEZE" and (action.get("channel") == "NIGHT") != night_channel(now):
            raise RuleViolation("WRONG_CHANNEL")
    elif action.get("channel"):
        raise RuleViolation("WRONG_CHANNEL")
    if bank == "SKY" and not has("ST-"):
        raise RuleViolation("EVIDENCE_MISSING")


def split_amount(bank: str, amount: int) -> list[int]:
    if amount <= 0:
        raise RuleViolation("Amount must be positive whole Taka")
    if bank != "DOEL":
        return [amount]
    return [50000] * (amount // 50000) + ([amount % 50000] if amount % 50000 else [])


def validate_release(bank, account_id, evidence, *, identity_verified, court_hold=False):
    if court_hold or not identity_verified:
        raise RuleViolation("CN-02/CN-04 release prohibited")
    prefix = "ST-" if bank in ("DOEL", "NEON", "SKY") else "TX-"
    if account_id not in evidence or not any(e.startswith(prefix) for e in evidence):
        raise RuleViolation("EVIDENCE_MISSING")
