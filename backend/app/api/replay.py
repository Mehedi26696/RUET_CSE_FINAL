"""One case, minute by minute: what happened, what the system knew, and which rule was in force.

Read only. Every time is city time. Nothing is guessed: each entry comes from a saved event, step or action.
"""

import re
from bisect import bisect_right
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.agent.casework import describe_result
from app.agent.graph import get_rules
from app.agent.text import mask_for_bank
from app.api.auth import require_admin, require_approved_bank
from app.api.portal import case_progress, check_case, timeline
from app.db.models import Action, Case, CaseStep, Correction, Event, Freeze, Run, TransferGraph
from app.db.session import Session
from app.rules.policy import freeze_routes

router = APIRouter(tags=["Replay"])
TITLES = {
    "DECISION": "Decision",
    "UNSURE": "Decision, with doubts",
    "PLAN": "Requests planned",
    "VALIDATION_BLOCK": "Safety check stopped a step",
    "RELEASE_CHECK": "Second check agreed to the release",
    "REPLY": "Reply sent",
    "LINKED": "Linked to another report",
    "DUPLICATE": "Same theft as another report",
    "MONEY_HELD": "Caller told that the money is held",
    "CLOSED": "Case closed",
}
OPERATIONS = {
    "freeze_trail": "Judged the accounts on the trail",
    "close": "Decided the outcome",
    "action": "Decided the next step",
    "reply": "Wrote a reply",
    "link": "Recognised a theft that was already reported",
    "read_documents": "Looked up a bank document",
}


# What a blocked step means to an officer. The exact wording was written for the AI.
BLOCKS = [
    ("schema", "The AI's answer was incomplete, so it had to answer again"),
    ("close needs", "The AI's answer was incomplete, so it had to answer again"),
    ("number with no source", "A message to the caller had a number that no record supports, so it was rewritten"),
    ("names an account", "A message to the caller named someone else's account, so it was rewritten"),
    ("nobserved evidence", "The AI named evidence that isn't on file, so the step wasn't sent"),
    ("These judgements are already saved", "This decision was already made, so nothing was sent again"),
    ("EVIDENCE_MISSING", "The bank needs more evidence for this request"),
    ("Already fetched", "The AI asked for a record that it already had"),
    ("This financial investigation needs", "The AI wanted to reply before it had the evidence, so it had to go on"),
    ("more caller evidence", "The AI asked the caller for something it didn't need"),
    ("was already asked", "The caller had already been asked this"),
    ("supported decision", "The evidence wasn't enough to move money yet"),
    ("no longer running", "The run had ended"),
    ("reported stolen tonight", "This money was reported stolen tonight, so it can't be released"),
]


def when(value: str) -> datetime:
    return datetime.fromisoformat(value)


class CityClock:
    """Turns our server's time into city time, using the events that carry both."""

    def __init__(self, events, seconds_per_minute):
        pairs = sorted((e.created_at, when(e.payload["at"])) for e in events if e.payload.get("at"))
        self.real = [p[0] for p in pairs]
        self.city = [p[1] for p in pairs]
        self.speed = 60 / (seconds_per_minute or 60)

    def at(self, real: datetime) -> datetime:
        index = max(0, bisect_right(self.real, real) - 1)
        guess = self.city[index] + (real - self.real[index]) * self.speed
        if index + 1 < len(self.city):
            guess = min(guess, max(self.city[index], self.city[index + 1]))
        return guess


def result_title(action: dict, result: dict) -> str:
    status = result.get("status")
    if action["type"] == "ASK_CALLER":
        topic = action["info"].replace("_", " ").lower()
        return {
            "AVAILABLE": f"Caller answered: {topic}",
            "LATER": f"Caller will answer later: {topic}",
            "NONE": f"Caller has no {topic}",
        }.get(status, f"Question to the caller: {topic}")
    if action["type"] == "REQUEST_FREEZE" and status == "ACCEPTED":
        if result.get("renewed"):
            return "Temporary freeze renewed"
        return "Frozen for now" if result.get("kind") == "TEMPORARY" else "Frozen"
    if action["type"] == "CONFIRM_FREEZE" and status == "ACCEPTED":
        return "Freeze confirmed"
    if action["type"] == "RELEASE_FREEZE" and status == "ACCEPTED":
        return "Money released"
    return describe_result({**action, "amount": None, "account_id": None}, {**result, "reason": None})


def rule_text(rule) -> list[str]:
    lines = ["Needs a trace of the payment"]
    if rule.account_check:
        lines.append("Needs an account check")
    if rule.statement:
        lines.append("Needs the caller's statement")
    if rule.limit:
        lines.append(f"At most {rule.limit:,} Tk in one request")
    if rule.approval_above:
        lines.append(f"Above {rule.approval_above:,} Tk the duty manager must approve")
    if rule.police_above is not None:
        lines.append(f"Above {rule.police_above:,} Tk a police report is needed")
    if rule.confirm_police_above is not None:
        lines.append("Temporary. It ends unless it is renewed or confirmed")
        lines.append(f"Above {rule.confirm_police_above:,} Tk confirming needs a police report")
    return lines


async def build_replay(db, case: Case, bank: str | None = None) -> dict:
    run = await db.get(Run, case.run_uuid)
    context = case.context

    async def rows(model, *where):
        return (await db.scalars(select(model).where(*where).order_by(model.created_at))).all()

    events = await rows(Event, Event.run_uuid == run.id)
    if not events:
        raise HTTPException(404, "This case has no events to replay")
    steps = await rows(CaseStep, CaseStep.case_uuid == case.id)
    transfers = await rows(TransferGraph, TransferGraph.case_uuid == case.id)
    freezes = await rows(Freeze, Freeze.case_uuid == case.id)
    run_actions = await rows(Action, Action.run_uuid == run.id)
    actions = [a for a in run_actions if a.case_uuid == case.id]
    clock = CityClock(events, (run.clock or {}).get("seconds_per_minute"))
    results = {
        e.payload["action_id"]: when(e.payload["at"]) for e in events if e.kind == "ACTION_RESULT"
    }
    message = context.get("message", {})
    reported_at = next(
        (
            when(e.payload["at"])
            for e in events
            if e.kind == "MESSAGE" and e.payload.get("id") == case.message_id
        ),
        clock.at(case.created_at),
    )

    # Payments. A release request has no stolen trail, so it shows the payment that was frozen.
    hops = [
        {"ref": t.ref, "from": t.from_account, "from_bank": t.from_bank, "to": t.to_account, "to_bank": t.to_bank,
         "amount": t.amount, "at": when(t.data["at"]) if t.data.get("at") else reported_at,
         "known_at": max(reported_at, clock.at(t.created_at))}
        for t in transfers
    ]  # fmt: skip
    own = message.get("customer", {}).get("accounts", [])
    if not hops:
        for item in context.get("frozen_money", []):
            payment = context.get("transfers", {}).get(item["payment"]["ref"])
            if payment and payment["ref"] not in {h["ref"] for h in hops}:
                hops.append(
                    {"ref": payment["ref"], "from": payment["from_account"], "from_bank": payment["from_bank"],
                     "to": payment["to_account"], "to_bank": payment["to_bank"], "amount": payment["amount"],
                     "at": when(item["payment"]["at"]), "known_at": reported_at}
                )  # fmt: skip
                break

    # Other banks' accounts get a neutral name, so that an officer can follow them without seeing them.
    banks = {}
    for hop in hops:
        banks.setdefault(hop["from"], hop["from_bank"])
        banks.setdefault(hop["to"], hop["to_bank"])
    for account_id, account in context.get("accounts", {}).items():
        banks.setdefault(account_id, account.get("bank"))
    names, used = {}, {}
    for account_id, its_bank in banks.items():
        if bank and its_bank not in (bank, "CASH"):
            used[its_bank] = used.get(its_bank, 0) + 1
            names[account_id] = f"{its_bank} account {used[its_bank]}"
        else:
            names[account_id] = "Cash" if account_id == "CASH" else account_id

    def show(value) -> str:
        value = str(value or "")
        if not bank:
            return value
        for account_id, name in names.items():
            if account_id != "CASH" and name != account_id:
                value = re.sub(rf"\b{re.escape(account_id)}\b", name, value)
        return mask_for_bank(value, context, bank)

    # How each freeze changed over time.
    holds: dict[str, dict] = {}
    for freeze in freezes:
        first = next(
            (
                a
                for a in run_actions
                if a.payload["type"] == "REQUEST_FREEZE" and (a.result or {}).get("freeze_id") == freeze.city_freeze_id
            ),
            None,
        )
        began = results.get(first.city_action_id) if first else None
        holds[freeze.city_freeze_id] = {
            "account": freeze.account_id,
            "amount": freeze.amount,
            "asked_at": clock.at(first.created_at) if first else None,
            "states": []
            if began
            else [{"at": reported_at, "state": "HELD", "basis": freeze.basis, "note": "Frozen before this request"}],
        }
    for account_id in own:
        for freeze in context.get("accounts", {}).get(account_id, {}).get("freezes") or []:
            holds.setdefault(
                freeze["freeze_id"],
                {"account": account_id, "amount": freeze["amount"], "asked_at": None,
                 "states": [{"at": reported_at, "state": "HELD", "basis": freeze.get("basis"),
                             "note": "Frozen before this request"}]},
            )  # fmt: skip
    for action in run_actions:
        result, at = action.result or {}, results.get(action.city_action_id)
        hold = holds.get(result.get("freeze_id") or action.payload.get("freeze_id"))
        if not hold or not at or result.get("status") != "ACCEPTED":
            continue
        kind = action.payload["type"]
        if kind == "REQUEST_FREEZE" and result.get("renewed"):
            hold["states"].append({"at": at, "state": "TEMPORARY", "basis": action.payload["basis"], "note": "Renewed"})
        elif kind == "REQUEST_FREEZE":
            state = "TEMPORARY" if result.get("kind") == "TEMPORARY" else "HELD"
            hold["states"].append({"at": at, "state": state, "basis": action.payload["basis"], "note": "Frozen"})
        elif kind == "CONFIRM_FREEZE":
            hold["states"].append(
                {"at": at, "state": "HELD", "basis": action.payload.get("basis"), "note": "Confirmed"}
            )
        elif kind == "RELEASE_FREEZE":
            hold["states"].append({"at": at, "state": "RELEASED", "basis": None, "note": "Released"})
    for action in actions:  # Sent, and the bank hasn't answered yet.
        if action.payload["type"] == "REQUEST_FREEZE" and action.city_action_id and action.result is None:
            holds.setdefault(
                action.id,
                {
                    "account": action.payload["account_id"],
                    "amount": action.payload["amount"],
                    "asked_at": clock.at(action.created_at),
                    "states": [],
                },
            )
    changes = [e for e in events if e.kind == "RULE_CHANGE"]
    for event in events:
        at = when(event.payload["at"])
        if event.kind == "FREEZE_LAPSED" and event.payload["freeze_id"] in holds:
            holds[event.payload["freeze_id"]]["states"].append(
                {"at": at, "state": "LAPSED", "basis": None, "note": "Ended"}
            )
        if event.kind == "RULE_CHANGE":
            for hold in holds.values():
                before = [s for s in hold["states"] if s["at"] <= at]
                last = max(before, key=lambda s: s["at"], default=None)
                if last and last["basis"] == event.payload.get("withdrawn") and last["state"] in ("HELD", "TEMPORARY"):
                    hold["states"].append(
                        {"at": at, "state": "REVIEW", "basis": last["basis"],
                         "note": f"{last['basis']} was withdrawn"}
                    )  # fmt: skip
    for hold in holds.values():
        hold["states"].sort(key=lambda s: s["at"])

    # Evidence, and the minute it became known.
    evidence: dict[str, dict] = {}

    def learn(key, kind, text, at):
        if key and (key not in evidence or at < evidence[key]["known_at"]):
            evidence[key] = {"id": show(key), "kind": kind, "text": show(text), "known_at": at}

    first_look = min([h["known_at"] for h in hops], default=clock.at(steps[0].created_at) if steps else reported_at)
    for hop in hops:
        words = f"{hop['amount']:,} Tk from {names[hop['from']]} to {names[hop['to']]}"
        learn(hop["ref"], "Payment trace", words, hop["known_at"])
        for side in ("from", "to"):
            if hop[side] != "CASH" and hop[side] in context.get("accounts", {}):
                kind = (context["accounts"][hop[side]].get("type") or "").replace("_", " ").lower()
                learn(hop[side], "Account check", f"{kind} account at {banks[hop[side]]}".strip(), hop["known_at"])
    for account_id in own:
        if account_id in context.get("accounts", {}):
            learn(account_id, "Account check", "The caller's own account", first_look)
    for name in message.get("attachments") or []:
        learn(name if isinstance(name, str) else name.get("id"), "File", "Sent with the report", reported_at)
    for action in actions:
        at, result = results.get(action.city_action_id), action.result or {}
        if not at:
            continue
        if key := result.get("evidence_id") or result.get("approval_id"):
            if action.payload["type"] == "ESCALATE":
                learn(key, "Manager approval", f"{action.payload.get('amount', 0):,} Tk approved", at)
            else:
                learn(key, "Caller's answer", result.get("text") or "", at)
        for item in result.get("attachments") or []:
            learn(item if isinstance(item, str) else item.get("id"), "File", "Sent by the caller", at)
    for event in events:
        if event.kind == "CALLER_UPDATE" and event.payload.get("message_id") == case.message_id:
            at = when(event.payload["at"])
            learn(event.payload.get("evidence_id"), "Caller's answer", event.payload.get("text"), at)
            for item in event.payload.get("attachments") or []:
                learn(item if isinstance(item, str) else item.get("id"), "File", "Sent by the caller", at)

    # Which freeze rule each bank on the trail had, and from when until when.
    store, _ = await get_rules(run.id)
    titles = {d["id"]: d["title"] for d in store.documents} | {
        e.payload["document"]["id"]: e.payload["document"]["title"] for e in changes
    }
    involved = {b for a, b in banks.items() if b and b != "CASH" and a in {x for h in hops for x in (h["from"], h["to"])}}
    involved.add(case.bank)
    day_start = min(when(e.payload["at"]) for e in events)
    rules = []
    for its_bank in sorted(involved):
        known: dict[str, dict] = {}
        for index in range(len(changes) + 1):
            at = when(changes[index - 1].payload["at"]) if index else day_start
            active = {
                r.basis: r for r in freeze_routes(store, its_bank, at, [c.payload for c in changes[:index]])
            }
            for basis, rule in active.items():
                known.setdefault(
                    basis,
                    {"id": basis, "bank": its_bank, "title": titles.get(basis, basis), "from": at, "until": None,
                     "changed_tonight": index > 0, "text": rule_text(rule)},
                )  # fmt: skip
            for basis, entry in known.items():
                if basis not in active and entry["until"] is None:
                    entry["until"] = at
        rules += known.values()

    # What officers said about earlier cases and about this one. A bank reads only its own officers' words.
    used = {i for s in steps for i in (s.data or {}).get("influenced_correction_ids") or []}
    corrections = (
        await db.execute(
            select(Correction, Case.city_case_id, Run.city_run_id)
            .join(Case, Case.id == Correction.case_uuid)
            .join(Run, Run.id == Case.run_uuid)
            .where((Correction.case_uuid == case.id) | Correction.id.in_(used))
            .order_by(Correction.created_at)
        )
    ).all()
    advice, marked = {}, []
    for correction, its_case, its_run in corrections:
        mine = not bank or correction.bank == bank
        entry = {
            "id": correction.id,
            "bank": correction.bank,
            "text": correction.explanation if mine else "Written by another bank's officer",
            "case": f"{its_case or 'a message'}, run {its_run}" if mine else None,
            "step": next((t[5:] for t in correction.tags if t.startswith("step:")), None),
        }
        if correction.id in used:
            advice[correction.id] = entry
        if correction.case_uuid == case.id and mine:
            marked.append(entry)

    # Everything that happened, in order.
    moments = [
        {"id": "report", "at": reported_at, "kind": "REPORT", "title": "Message received",
         "text": show(message.get("text")) if not bank or case.bank == bank else "Reported at another bank"}
    ]  # fmt: skip
    wanted = [s for s in steps if s.kind in TITLES]
    for step, view in zip(wanted, timeline(case, wanted), strict=True):
        data = step.data or {}
        plan = data.get("plan") or {}
        arguments = plan.get("arguments") or data.get("arguments") or {}
        title = TITLES[step.kind]
        if step.kind in ("DECISION", "UNSURE"):
            title = OPERATIONS.get(view["operation"], title)
        text = step.summary if step.kind != "MONEY_HELD" else ""
        if step.kind == "VALIDATION_BLOCK":
            text = next((plain for start, plain in BLOCKS if start in text), text)
        if step.kind == "PLAN" and not (data.get("requests") or text):
            continue
        if moments[-1]["kind"] == step.kind == "VALIDATION_BLOCK" and moments[-1]["text"] == show(text):
            continue
        moments.append(
            {
                "id": step.id,
                "at": max(reported_at, clock.at(step.created_at)),
                "kind": step.kind,
                "title": title,
                "text": show(text),
                "verdicts": [
                    {
                        "account": names.get(account, show(account)),
                        "verdict": verdict,
                        "reason": show((arguments.get("reasons") or {}).get(account)),
                    }
                    for account, verdict in (arguments.get("verdicts") or {}).items()
                ],
                "used": [show(e) for e in dict.fromkeys(view["evidence"])],
                "basis": view["basis"],
                "corrections": [
                    advice[i] for i in data.get("influenced_correction_ids") or [] if i in advice
                ],
                "unsure": step.kind == "UNSURE",
                "missing": show(view["uncertain"]),
                "message": show(view["message_to_caller"])
                or (show(step.summary) if step.kind == "REPLY" else ""),
            }
        )
    for action in actions:
        at = results.get(action.city_action_id)
        kind = action.payload["type"]
        if not at or kind == "LIST_REQUESTS":
            continue
        result = action.result or {}
        good = result.get("status") in ("ACCEPTED", "APPROVED", "AVAILABLE")
        title = result_title(action.payload, result)
        target = action.payload.get("account_id") or next(
            (h["account"] for k, h in holds.items() if k == action.payload.get("freeze_id")), None
        )
        text = result.get("text") or (
            f"{action.payload['amount']:,} Tk in {target}" if action.payload.get("amount") else target or ""
        )
        moments.append(
            {
                "id": action.id,
                "at": at,
                "kind": kind,
                "title": title,
                "text": show(text),
                "asked_at": clock.at(action.created_at),
                "account": names.get(target),
                "used": [show(e) for e in action.payload.get("evidence", [])],
                "basis": [action.payload["basis"]] if action.payload.get("basis") else [],
                "ok": good,
                "reason": show(result.get("reason")),
            }
        )
    for event in events:
        if event.kind == "RULE_CHANGE" and event.payload.get("bank") in involved:
            document, withdrawn = event.payload["document"], event.payload.get("withdrawn")
            at = when(event.payload["at"])
            lines = {r["id"]: r["text"] for r in rules}
            affected = []
            for hold in holds.values():
                if not any(s["at"] == at and s["state"] == "REVIEW" for s in hold["states"]):
                    continue
                again = next((s["at"] for s in hold["states"] if s["at"] > at and s["state"] == "HELD"), None)
                affected.append(
                    {"account": names.get(hold["account"], show(hold["account"])), "amount": hold["amount"],
                     "confirmed_at": again}
                )  # fmt: skip
            moments.append(
                {
                    "id": event.id,
                    "at": at,
                    "kind": "RULE_CHANGE",
                    "title": f"{event.payload['bank']} changed its rules",
                    "text": f"{withdrawn} withdrawn, {document['id']} in force"
                    if withdrawn
                    else f"{document['id']} in force",
                    "rule_change": {
                        "before": {"id": withdrawn, "text": lines.get(withdrawn, [])} if withdrawn else None,
                        "after": {"id": document["id"], "text": lines.get(document["id"], [])},
                        "affected": affected,
                    },
                }
            )
        if event.kind == "FREEZE_LAPSED" and event.payload["freeze_id"] in holds:
            moments.append(
                {"id": event.id, "at": when(event.payload["at"]), "kind": "FREEZE_LAPSED", "ok": False,
                 "title": "Temporary freeze ended", "text": f"{event.payload['amount']:,} Tk",
                 "account": names.get(event.payload["account_id"])}
            )  # fmt: skip
    closed_at = max((m["at"] for m in moments if m["kind"] in ("CLOSED", "REPLY", "LINKED")), default=None)
    moments = [m for m in moments if m["kind"] != "RULE_CHANGE" or m["at"] >= reported_at]
    if closed_at and case.status != "OPEN":
        moments = [m for m in moments if m["at"] <= closed_at]
    moments.sort(key=lambda m: m["at"])

    # A release request: what the caller says, next to what the bank's own record shows.
    record = []
    for item in context.get("frozen_money", []):
        payment, sender, before = item["payment"], item["sent_by"], item["earlier_payments_from_this_sender"]
        kind = f", {sender['type'].replace('_', ' ').lower()} account" if sender.get("type") else ""
        record.append(
            f"{payment['amount']:,} Tk came from {sender.get('owner') or 'an unknown owner'} ({sender['account']}{kind})"
        )
        if payment.get("memo"):
            record.append(f"Payment note: {payment['memo']}")
        record.append(
            f"This sender had paid {before['times']} times before, {before['total']:,} Tk in total"
            if before["times"]
            else "This sender had never paid this account before"
        )

    # Accounts, placed by how far the money had travelled.
    depth = {}
    targets = {h["to"] for h in hops}
    frontier = [h["from"] for h in hops if h["from"] not in targets or h["from"] in own]
    for account_id in frontier:
        depth[account_id] = 0
    for hop in sorted(hops, key=lambda h: h["at"]):
        if hop["from"] not in depth:
            depth[hop["from"]] = 0
        depth[hop["to"]] = max(depth.get(hop["to"], 0), depth[hop["from"]] + 1)
    nodes = []
    for account_id, level in depth.items():
        visible = not bank or banks[account_id] == bank
        nodes.append(
            {
                "id": names[account_id],
                "bank": banks[account_id],
                "depth": level,
                "type": (context.get("accounts", {}).get(account_id, {}).get("type") or "") if visible else "",
                "caller": account_id in own,
            }
        )

    live = run.status == "RUNNING"
    early = [h["at"] for h in hops if h["at"] > reported_at - timedelta(hours=3)]
    start = min([reported_at, *early]) - timedelta(minutes=1)
    end = moments[-1]["at"]
    if live and case.status == "OPEN":
        end = max(end, clock.at(datetime.now(UTC)))
    return {
        "id": case.id,
        "city_case_id": case.city_case_id,
        "run": run.city_run_id,
        "bank": case.bank,
        "status": case.status,
        "live": live and case.status == "OPEN",
        "progress": case_progress(case),
        "start": start,
        "end": end + timedelta(minutes=1),
        "reported_at": reported_at,
        "claim": {"says": next(m["text"] for m in moments if m["kind"] == "REPORT"), "record": [show(line) for line in record]} if record else None,
        "nodes": nodes,
        "hops": [
            {
                "id": f"hop-{index}",
                "from": names[h["from"]],
                "to": names[h["to"]],
                "amount": h["amount"],
                "at": h["at"],
                "known_at": h["known_at"],
                "ref": h["ref"] if not bank or bank in (h["from_bank"], h["to_bank"]) else None,
            }
            for index, h in enumerate(sorted(hops, key=lambda h: h["at"]))
        ],
        "holds": [
            {"id": key, **hold, "account": names.get(hold["account"], show(hold["account"]))}
            for key, hold in holds.items()
            if hold["states"] or hold["asked_at"]
        ],
        "evidence": sorted(evidence.values(), key=lambda e: e["known_at"]),
        "rules": rules,
        "moments": moments,
        "marked_wrong": marked,
    }


@router.get("/api/admin/cases/{case_uuid}/replay", dependencies=[Depends(require_admin)])
async def admin_replay(case_uuid: str):
    async with Session() as db:
        case = await db.get(Case, case_uuid)
        if not case:
            raise HTTPException(404, "Case not found")
        return await build_replay(db, case)


@router.get("/api/portal/cases/{case_uuid}/replay")
async def officer_replay(case_uuid: str, user=Depends(require_approved_bank)):
    async with Session() as db:
        return await build_replay(db, await check_case(db, case_uuid, user.bank), user.bank)
