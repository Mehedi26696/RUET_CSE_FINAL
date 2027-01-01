from dataclasses import dataclass
from datetime import date, datetime

ISSUERS = {"CITY", "BCB", "DOEL", "NEON", "OHB", "SKY"}


class RuleViolation(ValueError):
    pass


@dataclass
class RuleStore:
    documents: list[dict]

    def active(self, at: datetime, changes: list[dict] = ()) -> list[dict]:
        docs = {d["id"]: d for d in self.documents}
        withdrawn = set()
        for change in changes:
            withdrawn.add(change["withdrawn"])
            docs[change["document"]["id"]] = change["document"]
        applicable = [
            d
            for d in docs.values()
            if d["issuer"] in ISSUERS
            and date.fromisoformat(d["effective"]) <= at.date()
            and d["id"] not in withdrawn
            and not d.get("withdrawn_at")
        ]
        replaced = {d["replaces"] for d in applicable if d.get("replaces")}
        return sorted(
            [d for d in applicable if d["id"] not in replaced],
            key=lambda d: (d["effective"], "circular" in d["title"].lower()),
            reverse=True,
        )

    def require(self, basis, bank, at, changes=()):
        doc = next((d for d in self.active(at, changes) if d["id"] == basis), None)
        if not doc or doc["issuer"] not in (bank, "CITY"):
            raise RuleViolation("BASIS_INVALID")
        return doc


def full_identity(
    account: dict, customer_id: str, now: datetime, *, otp=False, recent_activity=False, owned_accounts=()
) -> bool:
    if account.get("customer_id") == customer_id:
        return True
    if account.get("account_id") in owned_accounts:
        return True
    changed = account.get("sim_changed")
    if changed and (now - datetime.fromisoformat(changed)).total_seconds() <= 72 * 3600:
        return bool(otp and recent_activity)
    return bool(otp and recent_activity)


def night_channel(at: datetime) -> bool:
    minute = at.hour * 60 + at.minute
    return minute >= 23 * 60 + 30 or minute < 6 * 60
