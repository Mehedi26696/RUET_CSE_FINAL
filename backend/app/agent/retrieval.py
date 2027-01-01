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


def relevant_documents(documents: list[dict], context: dict, event: dict) -> list[dict]:
    """Bound context by lexical relevance; retain all fraud and city safety policies."""
    message = context.get("message", {})
    query = " ".join(
        [message.get("text", ""), str(event.get("text", "")), str(context.get("last_validation_error", ""))]
    )
    words = set(re.findall(r"[\w]{3,}", query.lower()))
    ranked = []
    for doc in documents:
        body = doc.get("body") or doc.get("extracted_text") or ""
        title = doc["title"].lower()
        mandatory = doc["id"] in {"CN-01", "CN-02", "CN-03", "CN-04"} or any(
            term in title for term in ("fraud", "freeze", "protection manual", "semester fees", "night")
        )
        score = len(words & set(re.findall(r"[\w]{3,}", (title + " " + body).lower())))
        ranked.append((mandatory, score, doc))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected, total = [], 0
    for mandatory, _, doc in ranked:
        length = len(str(doc))
        if not mandatory and (len(selected) >= 20 or total + length > 100000):
            continue
        selected.append(doc)
        total += length
    return selected
