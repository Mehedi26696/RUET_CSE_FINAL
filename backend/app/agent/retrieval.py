import re


def words_of(text: str | None) -> set[str]:
    return set(re.findall(r"[\w\u0980-\u09ff]{4,}", (text or "").lower()))


def account_types(context: dict) -> set[str]:
    """The kinds of account that the money went to, without the caller's own."""
    own = context.get("message", {}).get("customer", {}).get("accounts", [])
    return {a["type"] for k, a in context.get("accounts", {}).items() if k not in own and a.get("type")}


def similarity(correction, before: dict, context: dict) -> int:
    """How much the corrected case looks like this one. The two callers may write in different languages."""
    now, then = context.get("message", {}).get("text"), before.get("message", {}).get("text")
    same_request = bool(context.get("frozen_money")) == bool(before.get("frozen_money"))
    followed_money = bool(context.get("money_trail")) and bool(before.get("money_trail"))
    return (
        2 * (same_request and followed_money)
        + len(account_types(context) & account_types(before))
        + min(3, len(words_of(now) & words_of(then)))
        + min(3, len(words_of(now) & words_of(correction.explanation)))
    )


def relevant_corrections(rows, context: dict, limit=3):
    """The corrections of the most similar earlier cases. `rows` holds (correction, context of its case)."""
    ranked = [(similarity(c, before or {}, context), c) for c, before in rows]
    ranked.sort(key=lambda item: -item[0])  # Stable, so the newest stays first among equals.
    return [c for score, c in ranked if score >= 2][:limit]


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
