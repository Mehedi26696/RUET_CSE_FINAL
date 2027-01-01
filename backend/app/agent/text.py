"""Numbers, references and privacy checks in Bangla, Banglish and English text."""

import re

from app.logging_config import PHONE
from app.rules.policy import BANGLA_DIGITS

ACCOUNT = re.compile(r"\b(?:BC|NB|DW|OH|SK)-\d{3,}\b")
TRANSFER = re.compile(r"\bTX-\d{3,}\b")
UNITS = {
    1_000: r"hazar|hajar|hajaar|thousand|k\b|হাজার",
    100_000: r"lakh|lac|lakhs|লাখ|লক্ষ",
}


def normalise(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", (text or "").translate(BANGLA_DIGITS))


def amounts_in(text: str) -> set[int]:
    """`85 hajar` is 85000, and `1 lakh 30 hajar` is 130000 as well as its parts."""
    clean = normalise(text).lower()
    found = {int(n) for n in re.findall(r"\d+", clean) if len(n) < 12}
    previous = None
    pattern = "|".join(f"(?P<u{unit}>{names})" for unit, names in UNITS.items())
    for match in re.finditer(rf"(\d+(?:\.\d+)?)\s*(?:{pattern})", clean):
        unit = next(u for u in UNITS if match.group(f"u{u}"))
        value = int(float(match.group(1)) * unit)
        found.add(value)
        if previous and match.start() - previous[1] < 4:
            found.add(previous[0] + value)
        previous = (value, match.end())
    return found


def is_police_report(text: str, ref: str, amount: int) -> bool:
    """NB-M03 1.3: the amount and the transaction on the report must match our records."""
    if not re.search(r"police|general diary|\bGD\b|পুলিশ|থানা|জিডি|সাধারণ ডায়েরি", text or "", re.I):
        return False
    return ref in text and amount in amounts_in(text)


def reply_problem(text: str, context: dict, sources: list[str], own_amounts=()) -> str | None:
    """Why this message may not be sent to the caller, or None when it is safe."""
    message = context.get("message", {})
    customer = message.get("customer", {})
    mine = set(customer.get("accounts", []))
    said = " ".join(
        [message.get("text", ""), message.get("transfer_ref") or ""]
        + [u.get("text") or "" for u in context.get("updates", [])]
        + [r["result"].get("text") or "" for r in context.get("results", {}).values()]
    )
    if not text or len(text.strip()) < 15:
        return "the message is empty"
    if set(ACCOUNT.findall(text)) - mine - set(ACCOUNT.findall(said)):
        return "it names an account that isn't the caller's"
    if set(TRANSFER.findall(text)) - set(TRANSFER.findall(said)):
        return "it names a transaction that the caller didn't mention"
    if PHONE.search(text) and not any(PHONE.search(s) for s in sources):
        return "it contains a phone number"
    for account in context.get("accounts", {}).values():
        owner = account.get("owner")
        if owner and owner != customer.get("name") and owner.lower() in text.lower():
            if owner.lower() not in said.lower():
                return "it names another customer"
    allowed = amounts_in(said) | set(own_amounts) | {2026, 2027}
    for source in sources:
        allowed |= amounts_in(source)
    invented = {n for n in amounts_in(text) if n >= 1000} - allowed
    # A sum such as `1 lakh 30 hajar` also yields its parts; those are harmless when the whole is known.
    if invented and not any(n in allowed for n in amounts_in(text) if n >= max(invented)):
        return f"it contains a number with no source: {sorted(invented)}"
    return None


def mask_for_bank(text: str, context: dict, bank: str) -> str:
    """Hide other banks' accounts, owners and phone numbers from an officer of `bank`."""
    accounts = context.get("accounts", {})
    prefixes = {"BCB": "BC", "NEON": "NB", "DOEL": "DW", "OHB": "OH", "SKY": "SK"}
    # The caller wrote to this bank as its customer, so it knows the name, whatever they have elsewhere.
    message = context.get("message", {})
    here = message.get("bank") == bank
    customers = {a["owner"] for a in accounts.values() if here and a.get("bank") == bank and a.get("owner")}
    for account in accounts.values():
        if account.get("bank") != bank and account.get("owner") and account["owner"] not in customers:
            text = re.sub(re.escape(account["owner"]), "[other bank's customer]", text, flags=re.I)
    name = message.get("customer", {}).get("name")
    if name and message.get("bank") != bank and name not in customers:
        text = re.sub(re.escape(name), "[other bank's customer]", text, flags=re.I)
    text = ACCOUNT.sub(
        lambda m: m.group() if m.group().startswith(prefixes[bank] + "-") else "[other bank's account]", text
    )
    return PHONE.sub("[phone]", text)
