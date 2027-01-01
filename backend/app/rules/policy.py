"""Freeze rules as data: the built-in routes, and replacements published during a run.

A replacement may be in English, Bangla or both. Language that can't be read is a visible
RuleViolation, never a guessed banking permission.
"""

import re
from dataclasses import dataclass

from app.rules.engine import RuleViolation

BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


@dataclass(frozen=True)
class Policy:
    basis: str
    limit: int | None = None
    police_above: int | None = None
    statement: bool = False
    account_check: bool = False
    no_split: bool = False
    approval_above: int | None = None
    confirm_police_above: int | None = None  # only for temporary routes

    def validate(self, action, account, existing):
        evidence = set(action["evidence"])

        def has(prefix):
            return any(e.startswith(prefix) for e in evidence)

        amount = action.get("amount", 1)
        confirming = action.get("type") == "CONFIRM_FREEZE"
        if self.limit and amount > self.limit and not confirming:
            raise RuleViolation("OVER_LIMIT")
        police_above = self.confirm_police_above if confirming else self.police_above
        if police_above is not None and amount > police_above and not has("F-"):
            raise RuleViolation("POLICE_REPORT_REQUIRED")
        if self.approval_above is not None and amount > self.approval_above and not has("AP-"):
            raise RuleViolation("ESCALATION_REQUIRED")
        if self.statement and not has("ST-") or self.account_check and account["account_id"] not in evidence:
            raise RuleViolation("EVIDENCE_MISSING")
        if (
            self.no_split
            and action["type"] == "REQUEST_FREEZE"
            and any(f["account_id"] == account["account_id"] for f in existing)
        ):
            raise RuleViolation("DUPLICATE_REQUEST")


BASE_ROUTES = {
    "BCB": [Policy("BC-M04", approval_above=100_000, no_split=True)],
    "DOEL": [Policy("DW-C11", limit=50_000)],
    "NEON": [
        Policy("NB-M03", police_above=25_000),
        Policy("NB-C14", statement=True, confirm_police_above=25_000),
    ],
    "OHB": [Policy("OH-M05", account_check=True)],
    "SKY": [Policy("SK-M01", statement=True)],
}

NUMBER = r"([\d,]+)\s*(?:tk|taka|৳|টাকা)"
POLICE = r"(?:police|\bgd\b|পুলিশ|জিডি)"
APPROVAL = r"(?:approval|manager|অনুমোদন|ম্যানেজার)"


def compile_policy(doc: dict) -> Policy:
    if doc.get("policy"):
        return Policy(doc["id"], **doc["policy"])
    text = (doc.get("body") or doc.get("extracted_text") or "").lower().replace("**", "")
    text = text.translate(BANGLA_DIGITS)
    # A manual also has a section on releasing a freeze. Its evidence isn't needed to place one.
    text = re.split(r"\n[#\s\d.০-৯]*[^\n]{0,20}(?:releas|তুলে নেওয়া)[^\n]{0,40}\n", text, maxsplit=1)[0]
    if not re.search(r"trace|ট্রেস", text) or not re.search(r"freeze|ফ্রিজ", text):
        raise RuleViolation(f"Unsupported replacement policy {doc['id']}: no explicit freeze/trace authority")
    stop = r"[^.।\n]*?"
    maximum = re.search(
        rf"(?:one request{stop}|per request{stop}|limit{stop}|এক অনুরোধে{stop}|প্রতি অনুরোধে{stop}|সর্বোচ্চ{stop}){NUMBER}",
        text,
    )

    def above(subject):
        return re.search(rf"(?:above|over|more than)\s*{NUMBER}{stop}{subject}", text) or re.search(
            rf"{NUMBER}র?\s*(?:বেশি|উপরে|ওপরে){stop}{subject}", text
        )

    police, approval = above(POLICE), above(APPROVAL)
    approval = approval or re.search(
        rf"up to(?: and including)?\s*{NUMBER}[^.]*\.\s*a\s+larger\s+amount\s+needs\s+an?\s+{APPROVAL}", text
    )
    unlimited = re.search(
        r"no upper limit|any amount|no amount limit|no limit|যেকোনো পরিমাণ|সীমা নেই", text
    )
    if not maximum and not unlimited and not police and not approval:
        raise RuleViolation(f"Unsupported replacement policy {doc['id']}: amount semantics ambiguous")

    def value(match):
        return int(match.group(1).replace(",", "")) if match else None

    temporary = bool(re.search(r"temporary freeze|অস্থায়ী", text))
    return Policy(
        doc["id"],
        limit=value(maximum),
        police_above=None if temporary else value(police),
        confirm_police_above=value(police) if temporary else None,
        statement=bool(re.search(r"statement|বক্তব্য|বিবৃতি|জবানবন্দি", text)),
        account_check=bool(re.search(r"account check|অ্যাকাউন্ট চেক", text)),
        no_split=bool(re.search(r"do not split|one (?:freeze )?request per account|একটিই? অনুরোধ", text)),
        approval_above=value(approval),
    )


def freeze_routes(store, bank: str, now, changes=()) -> list[Policy]:
    """Every rule that allows a freeze at this bank now, in order of preference."""
    active = {d["id"]: d for d in store.active(now, changes)}
    routes = [r for r in BASE_ROUTES.get(bank, []) if r.basis in active]
    known = {r.basis for r in routes}
    for change in changes:
        doc = change["document"]
        if doc["issuer"] != bank or doc["id"] not in active or doc["id"] in known:
            continue
        try:
            routes.insert(0, compile_policy(doc))
        except RuleViolation:
            continue  # Not a freeze rule, or unreadable: never guess a permission from it.
    return routes
