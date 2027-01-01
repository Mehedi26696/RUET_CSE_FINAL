import re


def verified_identity_factors(context: dict, account_id: str) -> tuple[bool, bool]:
    results = list(context.get("results", {}).values())
    codes = [
        item["result"].get("code")
        for item in results
        if item["request"]["type"] == "SEND_CODE" and item["request"].get("account_id") == account_id
    ]
    answers = {
        item["request"].get("info"): item["result"].get("text", "")
        for item in results
        if item["request"]["type"] == "ASK_CALLER" and item["result"].get("status") == "AVAILABLE"
    }
    otp = any(str(code) in re.findall(r"\b\d+\b", answers.get("ONE_TIME_CODE", "")) for code in codes if code)
    history = context.get("observations", {}).get(f"transfers:{account_id}", {}).get("transfers", [])
    statement = answers.get("RECENT_ACTIVITY", "").lower().replace(",", "")
    recent = any(
        t["ref"].lower() in statement
        or (str(t["amount"]) in statement and t.get("other", "__absent__").lower() in statement)
        for t in history
    )
    return otp, recent
