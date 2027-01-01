"""Follow reported money with plain code, and decide which bank requests it needs.

The AI judges people. Amounts, evidence, limits and channels come from here.
"""

from datetime import timedelta

from app.agent.text import is_police_report
from app.rules.engine import night_channel

MAX_ACCOUNTS = 14
STATEMENTS = ("HOW_IT_HAPPENED", "AMOUNT_AND_TIME", "RECIPIENT")
LIVE = ("ACTIVE", "STARTING", "UNDER_REVIEW")
# NB-C14 says 30 minutes, but the city ended every temporary freeze we watched after exactly 20.
# Renewing early costs one request. Renewing late lets the money go.
TEMPORARY_LASTS = timedelta(minutes=20)


def unfrozen(account: dict, ours: set[str]) -> int | None:
    """Money in the account that no one else holds. None at a bank that doesn't share balances."""
    if account.get("balance") is None:
        return None
    held = sum(
        f["amount"]
        for f in account.get("freezes") or []
        if f["status"] in LIVE and f["freeze_id"] not in ours
    )
    return max(0, account["balance"] - held)


def onward(received: int, arrived_at: str, rows: list[dict], available: int | None) -> list[tuple[dict, int]]:
    """The later payments that carried this money away, each with the part that it carried."""
    later = sorted((r for r in rows if r["dir"] == "OUT" and r["at"] >= arrived_at), key=lambda r: -r["amount"])
    if available is None:
        available = max(0, received - sum(r["amount"] for r in later))
    moved, carried = received - min(received, available), []
    for row in later:
        left = received - sum(part for _, part in carried)
        if left <= 0:
            break
        # A payment of at least half of it, soon after, is the money moving on whatever else is there.
        if row["amount"] * 2 >= received or sum(part for _, part in carried) < moved:
            carried.append((row, min(row["amount"], left)))
    return carried


async def trace_money(get, ref: str, ours: set[str]) -> dict:
    """Follow one payment to every place where its money is now."""
    nodes, accounts, transfers, histories = [], {}, {}, {}
    queue, seen = [(ref, None, [])], set()
    while queue and len(accounts) < MAX_ACCOUNTS:
        current, part, via = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        payment = await get(f"/transfers/{current}")
        if not payment:
            continue
        transfers[current] = payment
        received = min(part or payment["amount"], payment["amount"])
        target = payment["to_account"]
        node = {
            "stolen_ref": ref,
            "trace": current,
            "account": target,
            "bank": payment["to_bank"],
            "arrived_at": payment["at"],
            "received": received,
            "via": via,
        }
        nodes.append(node)
        if target == "CASH":
            node["still_there"] = 0
            continue
        if target not in accounts:
            accounts[target] = await get(f"/accounts/{target}") or {"account_id": target, "bank": node["bank"]}
            histories[target] = (await get(f"/accounts/{target}/transfers") or {}).get("transfers", [])
        available = unfrozen(accounts[target], ours)
        carried = onward(received, payment["at"], histories[target], available)
        left = received - sum(p for _, p in carried)
        node["type"] = accounts[target].get("type")
        node["still_there"] = left if available is None else min(left, available)
        node["moved_on"] = [
            {"ref": r["ref"], "amount": r["amount"], "at": r["at"], "to": r.get("other") or r["other_bank"]}
            for r, _ in carried
        ]
        queue += [(r["ref"], p, [*via, target]) for r, p in carried]
    return {"nodes": nodes, "accounts": accounts, "transfers": transfers, "histories": histories}


def digest(rows: list[dict], since: str, limited=False) -> dict:
    """Tonight in full and the past as totals: enough to tell a shop from a mule, in few tokens."""
    past: dict[str, dict] = {}
    for row in rows:
        if row["at"] >= since:
            continue
        key = f"{row['dir']} {row.get('other') or row['other_bank']}"
        item = past.setdefault(key, {"with": key, "times": 0, "total": 0, "largest": 0, "memos": []})
        item["times"] += 1
        item["total"] += row["amount"]
        item["largest"] = max(item["largest"], row["amount"])
        if row.get("memo") and row["memo"] not in item["memos"] and len(item["memos"]) < 2:
            item["memos"].append(row["memo"])
    if limited:
        return {
            "tonight": [r for r in rows if r["at"] >= since][:20],
            "before_tonight": "Not shared by this bank. Compare with accounts.monthly; absence proves nothing.",
        }
    regular = sorted(past.values(), key=lambda i: (-i["times"], -i["total"]))
    return {
        "tonight": [r for r in rows if r["at"] >= since][:20],
        "before_tonight": {
            "transfers": sum(i["times"] for i in regular),
            "different_parties": len(regular),
            "most_regular": regular[:8],
        },
    }


def frozen_payments(rows: list[dict], amount: int) -> list[dict]:
    """The received payments that a freeze of this amount is most likely about, newest first."""
    received = sorted((r for r in rows if r["dir"] == "IN"), key=lambda r: r["at"], reverse=True)
    exact = [r for r in received if r["amount"] == amount]
    return exact[:2] or [r for r in received if r["amount"] > amount][:1]


def describe_frozen(freeze: dict, row: dict, payer: dict, rows: list[dict]) -> dict:
    """The frozen payment next to its sender, and how often that sender had paid before."""
    earlier = [
        r for r in rows if r["dir"] == "IN" and r.get("other") == row.get("other") and r["at"] < row["at"]
    ]
    return {
        "freeze_id": freeze["freeze_id"],
        "frozen_amount": freeze["amount"],
        "payment": {k: row.get(k) for k in ("ref", "at", "amount", "memo")},
        "sent_by": {
            "account": row.get("other") or f"unknown account at {row.get('other_bank')}",
            **{k: payer.get(k) for k in ("owner", "type", "opened") if payer.get(k)},
        },
        "earlier_payments_from_this_sender": {
            "times": len(earlier),
            "total": sum(r["amount"] for r in earlier),
            "memos": sorted({r["memo"] for r in earlier if r.get("memo")})[:3],
        },
    }


def first_time_payments(rows: list[dict], since: str) -> list[str]:
    """Tonight's payments to someone this account never paid before: possibly more of the same theft."""
    known = {r.get("other") for r in rows if r["at"] < since and r.get("other") not in (None, "CASH")}
    fresh = [
        r
        for r in rows
        if r["dir"] == "OUT"
        and r["at"] >= since
        and (r.get("other") not in known if r.get("other") else not r.get("dealt_before", False))
    ]
    return [r["ref"] for r in sorted(fresh, key=lambda r: -r["amount"])[:4]]


def police_files(context: dict, refs: list[str]) -> list[str]:
    transfers = context.get("transfers", {})
    return [
        f["id"]
        for f in context.get("attachments_text", [])
        if any(r in transfers and is_police_report(f["text"], r, transfers[r]["amount"]) for r in refs)
    ]


def asked(actions: list[dict], info: str) -> str | None:
    """PENDING, AVAILABLE or NONE for something we asked the caller, or None if we never did."""
    states = [
        "PENDING" if a["status"] != "DONE" else (a["result"] or {}).get("status", "NONE")
        for a in actions
        if a["payload"].get("type") == "ASK_CALLER" and a["payload"].get("info") == info
    ]
    return next((s for s in ("AVAILABLE", "PENDING", "NONE") if s in states), None)


def ask_for(kinds, actions) -> tuple[list[dict], bool]:
    """The next question to ask, and whether an answer is still on its way."""
    states = {k: asked(actions, k) for k in kinds}
    if any(s == "PENDING" for s in states.values()):
        return [], True
    fresh = next((k for k, s in states.items() if s is None), None)
    return ([{"type": "ASK_CALLER", "info": fresh}], True) if fresh else ([], False)


def plan_freezes(*, context, routes_for, freezes, actions, now) -> dict:
    """Every request to send now. `unknown` lists accounts that the AI still has to judge."""
    refs, verdicts = context.get("stolen_refs", []), context.get("verdicts", {})
    evidence = context.get("evidence", [])
    police = police_files(context, refs)
    statements = [e for e in evidence if e.startswith("ST-")]
    submit, unknown, notes, waiting = [], [], [], False
    by_account: dict[str, list[dict]] = {}
    for node in context.get("money_trail", []):
        if node["stolen_ref"] not in refs or node["account"] == "CASH":
            continue
        if any(verdicts.get(v) in ("HONEST_SHOP", "NORMAL") for v in node["via"]):
            continue  # Money that an honest shop spent is no longer stolen money.
        by_account.setdefault(node["account"], []).append(node)
    for account_id, nodes in by_account.items():
        record = context["accounts"].get(account_id, {})
        bank = nodes[0]["bank"]
        present = sum(n["still_there"] for n in nodes)
        ours = {f["id"] for f in freezes}
        available = unfrozen(record, ours)
        if available is not None:
            present = min(present, available)
        requests = [
            a
            for a in actions
            if a["payload"].get("type") == "REQUEST_FREEZE" and a["payload"]["account_id"] == account_id
        ]
        pending = [a for a in requests if a["status"] != "DONE"]
        held = sum(f["amount"] for f in freezes if f["account_id"] == account_id and f["status"] in LIVE)
        missing = present - held - sum(a["payload"]["amount"] for a in pending)
        if pending:
            waiting = True
        if missing <= 0 or held and missing * 10 < present:
            continue
        if any(f.get("basis") == "CN-04" for f in record.get("freezes") or []):
            notes.append(f"{account_id}: court hold, left alone (CN-04)")
            continue
        verdict = verdicts.get(account_id)
        if verdict != "SUSPECT":
            if verdict is None:
                unknown.append(account_id)
            continue
        refused = [a for a in requests if (a["result"] or {}).get("status") == "REJECTED"]
        if len(refused) >= 3:
            notes.append(f"{account_id}: refused {len(refused)} times, stopped asking")
            continue
        routes = routes_for(bank)
        if not routes:
            notes.append(f"{account_id}: no rule in force at {bank} allows a freeze")
            continue
        options = []
        for route in routes:
            amount = min(missing, route.limit) if route.limit else missing
            needs = []
            if route.statement and not statements:
                needs.append("ST")
            if route.police_above is not None and amount > route.police_above and not police:
                needs.append("F")
            approvals = [
                a["result"]["evidence_id"]
                for a in actions
                if a["payload"].get("type") == "ESCALATE"
                and (a["result"] or {}).get("status") == "APPROVED"
                and a["payload"]["account_id"] == account_id
                and a["payload"]["amount"] >= missing
            ]
            if route.approval_above is not None and amount > route.approval_above and not approvals:
                needs.append("AP")
            options.append((needs, route, approvals))
        # A caller can nearly always make a statement now, and rarely has a police report tonight.
        needs, route, approvals = min(options, key=lambda o: (len(o[0]), "F" in o[0]))
        if route.no_split and [a for a in requests if (a["result"] or {}).get("status") != "UNAVAILABLE"]:
            notes.append(f"{account_id}: {route.basis} allows one request per account")
            continue
        if "AP" in needs:
            escalations = [
                a
                for a in actions
                if a["payload"].get("type") == "ESCALATE" and a["payload"]["account_id"] == account_id
            ]
            if any(a["status"] != "DONE" for a in escalations):
                waiting = True
                continue
            if not escalations:
                submit.append(
                    {
                        "type": "ESCALATE",
                        "account_id": account_id,
                        "amount": missing,
                        "evidence": [*{n["trace"] for n in nodes}, account_id],
                    }
                )
                continue
            missing = min(missing, route.approval_above)  # Refused: the desk's own authority remains.
            needs = []
        if needs:
            questions, coming = ask_for(STATEMENTS if "ST" in needs else ("POLICE_REPORT",), actions)
            submit += [q for q in questions if q not in submit]
            waiting = waiting or coming
            if not coming:
                notes.append(f"{account_id}: {route.basis} needs evidence that the caller doesn't have")
            continue
        proof = [*sorted({n["trace"] for n in nodes if n["still_there"]}), account_id]
        if route.statement:
            proof.append(statements[-1])
        if approvals:
            proof.append(approvals[-1])
        if route.police_above is not None and missing > route.police_above:
            proof.append(police[0])
        step = route.limit or missing
        for amount in [step] * (missing // step) + ([missing % step] if missing % step else []):
            body = {
                "type": "REQUEST_FREEZE",
                "account_id": account_id,
                "amount": amount,
                "basis": route.basis,
                "evidence": proof,
            }
            if bank == "OHB" and night_channel(now):
                body["channel"] = "NIGHT"
            submit.append(body)
        if route.confirm_police_above is not None and missing > route.confirm_police_above and not police:
            submit += [q for q in ask_for(("POLICE_REPORT",), actions)[0] if q not in submit]
    return {"submit": submit, "unknown": unknown, "notes": notes, "waiting": waiting}


def outcome(context: dict, freezes: list[dict]) -> tuple[str, int, int]:
    """RECOVERED, PARTIAL or LOST, with how much was stolen and how much is held for good."""
    transfers = context.get("transfers", {})
    stolen = sum(transfers[r]["amount"] for r in context.get("stolen_refs", []) if r in transfers)
    held = sum(f["amount"] for f in freezes if f["status"] == "ACTIVE" and f["kind"] == "PERMANENT")
    return ("RECOVERED" if stolen and held >= stolen else "PARTIAL" if held else "LOST"), stolen, held
