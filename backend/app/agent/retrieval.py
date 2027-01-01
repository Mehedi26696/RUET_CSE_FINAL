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
    words = set(re.findall(r"[\w\u0980-\u09ff]{4,}", (message.get("text") or "").lower()))
    ranked = []
    for doc in documents:
        if doc["id"] in known:
            continue
        if doc["issuer"] in (message.get("bank"), "CITY"):
            found = set(re.findall(r"[\w\u0980-\u09ff]{4,}", (doc["title"] + " " + text_of(doc)).lower()))
            if len(words & found) >= 2:
                ranked.append((len(words & found), doc))
    selected, total = [], 0
    for _, doc in sorted(ranked, key=lambda r: (-r[0], r[1]["id"])):
        size = len(text_of(doc))
        if total + size <= limit:
            selected.append({"id": doc["id"], "title": doc["title"], "text": text_of(doc)[:20_000]})
            total += size
    return selected
