"""Conservative, deterministic compilation of live English rule replacements.

Unsupported language is a visible RuleViolation, never a guessed banking permission.
The decision agent can gather evidence or release under verified rules in response.
"""

import re
from dataclasses import dataclass

from app.rules.engine import RuleViolation


@dataclass(frozen=True)
class Policy:
    basis: str
    limit: int | None
    police_above: int | None
    statement: bool
    account_check: bool
    no_split: bool
    approval_above: int | None

    def validate(self, action, account, existing):
        evidence = set(action["evidence"])

        def has(prefix):
            return any(e.startswith(prefix) for e in evidence)

        amount = action.get("amount", 1)
        if self.limit and amount > self.limit:
            raise RuleViolation("OVER_LIMIT")
        if self.police_above is not None and amount > self.police_above and not has("F-"):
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


def compile_policy(doc: dict) -> Policy:
    text = (doc.get("body") or doc.get("extracted_text") or "").lower().replace("**", "")
    if not text or "trace" not in text or "freeze" not in text:
        raise RuleViolation(f"Unsupported replacement policy {doc['id']}: no explicit freeze/trace authority")
    number = r"([\d,]+)\s*(?:tk|taka|৳)"
    maximum = re.search(r"(?:one request[^.\n]*?|per request[^.\n]*?|limit[^.\n]*?)" + number, text)
    police = re.search(r"(?:above|over|more than)\s*" + number + r"[^.\n]*?(?:police|gd)", text)
    approval = re.search(r"(?:above|over|more than)\s*" + number + r"[^.\n]*?(?:approval|manager)", text)
    explicit_unlimited = any(
        s in text for s in ("no upper limit", "any amount", "no amount limit", "no limit")
    )
    if not maximum and not explicit_unlimited and not police and not approval:
        raise RuleViolation(f"Unsupported replacement policy {doc['id']}: amount semantics ambiguous")

    def value(match):
        return int(match.group(1).replace(",", "")) if match else None

    return Policy(
        doc["id"],
        value(maximum),
        value(police),
        "statement" in text,
        "account check" in text,
        "do not split" in text or "one request per account" in text,
        value(approval),
    )
