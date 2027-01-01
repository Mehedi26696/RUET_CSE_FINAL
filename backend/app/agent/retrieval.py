import re


def relevant_corrections(corrections, context: dict, limit=3):
    text = (
        context.get("message", {}).get("text", "")
        + " "
        + " ".join(account.get("type", "") for account in context.get("accounts", {}).values())
    )
    terms = set(re.findall(r"[\w]{4,}", text.lower()))
    ranked = []
    for correction in corrections:
        words = set(
            re.findall(r"[\w]{4,}", (correction.explanation + " " + " ".join(correction.tags)).lower())
        )
        score = len(words & terms)
        if score:
            ranked.append((score, correction))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [item for _, item in ranked[:limit]]


RULE_WORDS = re.compile(r"freeze|ফ্রিজ|fraud|জালিয়াতি|night|trace", re.I)


def text_of(doc: dict) -> str:
    return doc.get("body") or doc.get("extracted_text") or ""


def core_documents(documents: list[dict]) -> list[dict]:
    """The fraud rules of every bank. The order never changes, so the AI provider can cache them."""
    short = [d for d in documents if d["issuer"] == "CITY" or len(text_of(d)) < 2600]
    rules = {d["id"] for d in short if len(RULE_WORDS.findall(d["title"] + " " + text_of(d))) >= 3}
    # A circular that changes one of those rules names it, even when it never says "freeze".
    rules |= {d["id"] for d in short if any(i in text_of(d) for i in rules if not i.startswith("CN-"))}
    core = [
        {k: d.get(k) for k in ("id", "issuer", "title", "effective")} | {"text": text_of(d)}
        for d in documents
        if d["id"] in rules
    ]
    return sorted(core, key=lambda d: d["id"])


def relevant_documents(documents: list[dict], context: dict, event: dict, limit=12_000) -> list[dict]:
    """A few more documents of the caller's bank whose words match the question."""
    message = context.get("message", {})
    known = {d["id"] for d in core_documents(documents)}
    wanted = context.get("requested_documents", [])
    words = set(re.findall(r"[\w\u0980-\u09ff]{4,}", (message.get("text") or "").lower()))
    ranked = []
    for doc in documents:
        if doc["id"] in known:
            continue
        if doc["id"] in wanted:
            ranked.append((1_000, doc))
        elif doc["issuer"] in (message.get("bank"), "CITY"):
            found = set(re.findall(r"[\w\u0980-\u09ff]{4,}", (doc["title"] + " " + text_of(doc)).lower()))
            if len(words & found) >= 2:
                ranked.append((len(words & found), doc))
    selected, total = [], 0
    for score, doc in sorted(ranked, key=lambda r: (-r[0], r[1]["id"])):
        size = len(text_of(doc))
        if score == 1_000 or total + size <= limit:
            selected.append({"id": doc["id"], "title": doc["title"], "text": text_of(doc)[:20_000]})
            total += size
    return selected


def library(documents: list[dict], bank: str) -> dict:
    return {d["id"]: d["title"] for d in documents if d["issuer"] == bank}


def view_for_ai(context: dict) -> dict:
    """The facts once, in an order that only grows at the end."""
    accounts = {
        k: {f: v for f, v in a.items() if f not in ("phone",)} for k, a in context.get("accounts", {}).items()
    }
    digested = set(context.get("history", {}))
    view = {
        "message": context.get("message"),
        "accounts": accounts,
        "history": context.get("history", {}),
        "money_trail": context.get("money_trail", []),
        "frozen_money": context.get("frozen_money", []),
        "reported_refs": context.get("reported_refs", []),
        "possible_refs": context.get("possible_refs", []),
        "attachments_text": context.get("attachments_text", []),
        "updates": context.get("updates", []),
        "results": context.get("results", {}),
        "evidence": context.get("evidence", []),
        "other_lookups": {
            k: v
            for k, v in context.get("observations", {}).items()
            if not k.startswith("account:") and k.partition(":")[2] not in digested
        },
    }
    for key in (
        "available_attachments", "notices", "corrections", "other_cases", "library", "intent", "stolen_refs",
        "verdicts", "progress", "next_step", "city_now", "last_validation_error",
    ):
        if context.get(key) not in (None, [], {}):
            view[key] = context[key]
    view.setdefault("available_attachments", [])
    return view
