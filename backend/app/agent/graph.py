import json
from datetime import datetime
from typing import Literal, TypedDict

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from app.agent.cost_tracker import PostgresCostCallback
from app.agent.identity import verified_identity_factors
from app.agent.llm_router import router
from app.agent.pdf_ocr import extract
from app.agent.prompts import SYSTEM
from app.agent.release import guard_release, prepare_release
from app.agent.retrieval import (
    core_documents,
    library,
    relevant_corrections,
    relevant_documents,
    view_for_ai,
)
from app.agent.text import reply_problem
from app.city_client.client import action_key, city, record_error
from app.city_client.schemas import CloseCase, NewAction
from app.db.models import Action, Case, CaseStep, Correction, Document, Freeze, Notice, Run, TransferGraph
from app.db.session import Session
from app.rules.bank_matrix import split_amount, sufficient_freeze_basis, validate_freeze, validate_release
from app.rules.engine import RuleStore, RuleViolation, full_identity


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["FRAUD_REPORT", "RELEASE_REQUEST", "GENERAL_INQUIRY", "UNCERTAIN"]
    target_assessment: Literal["SUSPECT", "HONEST_SHOP", "NORMAL", "UNCERTAIN", "UNASSESSED"] = "UNASSESSED"
    operation: Literal[
        "freeze_trail",
        "link",
        "read_documents",
        "account",
        "transfers",
        "transfer",
        "attachment",
        "action",
        "reply",
        "close",
        "wait",
    ]
    arguments: dict = Field(default_factory=dict)
    summary: str
    unsure: bool
    evidence_sufficient: bool
    evidence_gap: str = ""
    influenced_correction_ids: list[str] = Field(default_factory=list)


class State(TypedDict):
    case_uuid: str
    event: dict
    iteration: int
    done: bool


async def get_rules(run_uuid):
    async with Session() as db:
        rows = (await db.scalars(select(Document).where(Document.scope.in_(["BASE", run_uuid])))).all()
    base = [r.data for r in rows if r.scope == "BASE"]
    changes = [r.data for r in rows if r.scope == run_uuid]
    return RuleStore(base), changes


async def ensure_city_case(db, run, case):
    if case.city_case_id:
        return
    # Reconcile non-idempotent open after a crash before creating another case.
    remote = await city.request("GET", f"/v1/runs/{run.city_run_id}", run_uuid=run.id)
    match = next((c for c in remote.get("cases", []) if case.message_id in c["message_ids"]), None)
    if match:
        case.city_case_id = match["case_id"]
    else:
        try:
            result = await city.request(
                "POST",
                f"/v1/runs/{run.city_run_id}/cases",
                run_uuid=run.id,
                body={"message_ids": [case.message_id]},
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 409:
                raise
            result = exc.response.json()
            if "case_id" not in result:
                raise
        case.city_case_id = result["case_id"]
    await db.commit()


async def submit_action(case_uuid, payload, operation):
    payload = NewAction.model_validate(payload).model_dump(mode="json", exclude_none=True)
    async with Session() as db:
        case = await db.get(Case, case_uuid)
        run = await db.get(Run, case.run_uuid)
        if run.status == "ENDED":
            raise RuleViolation("Run has ended")
        await ensure_city_case(db, run, case)
        key = action_key(run.id, case.id, operation, payload)
        action = await db.scalar(
            select(Action).where(Action.run_uuid == run.id, Action.idempotency_key == key)
        )
        if not action and payload["type"] in ("CONFIRM_FREEZE", "RELEASE_FREEZE"):
            pending = (
                await db.scalars(select(Action).where(Action.case_uuid == case.id, Action.status != "DONE"))
            ).all()
            duplicate = next(
                (
                    a
                    for a in pending
                    if a.payload.get("freeze_id") == payload.get("freeze_id")
                    and a.payload["type"] == payload["type"]
                ),
                None,
            )
            if duplicate:
                return duplicate.city_action_id
        if not action:
            action = Action(run_uuid=run.id, case_uuid=case.id, idempotency_key=key, payload=payload)
            db.add(action)
            await db.commit()  # Durable outbox before any network side effect.
        if action.city_action_id or action.status != "PENDING":
            return action.city_action_id
        return await send_action(db, run, case, action)


async def send_action(db, run, case, action):
    """Send one saved action, and record what is known when the bank doesn't answer normally."""
    try:
        result = await city.request(
            "POST",
            f"/v1/runs/{run.city_run_id}/cases/{case.city_case_id}/actions",
            run_uuid=run.id,
            key=action.idempotency_key,
            body=action.payload,
        )
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        try:
            reason = exc.response.json().get("error", str(code))
        except ValueError:
            reason = str(code)
        if code == 503:  # It did not happen. The watcher plans it again.
            action.status, action.result = "DONE", {"status": "UNAVAILABLE", "reason": reason}
        elif code == 504:  # It may have happened. LIST_REQUESTS tells.
            action.status = "UNKNOWN"
        elif 400 <= code < 500 and code != 429:
            action.status, action.result = "DONE", {"status": "REJECTED", "reason": reason}
        else:
            raise
        await db.commit()
        if reason == "RUN_FINISHED":
            raise
        if action.status == "DONE" and code != 503:
            raise RuleViolation(f"The city refused this request: {reason}") from exc
        return None
    action.city_action_id = result["action_id"]
    action.ready_at = datetime.fromisoformat(result["ready_at"])
    action.status = "STARTED"
    await db.commit()
    return action.city_action_id


def parse_plan(content: str) -> Plan:
    """Read the first JSON object. A model sometimes adds words, or a second object, after it."""
    start = content.find("{")
    try:
        value, _ = json.JSONDecoder().raw_decode(content[start:] if start >= 0 else content)
    except ValueError:
        value = content
    if isinstance(value, dict) and value.get("operation") in ("reply", "read_documents"):
        # No money moves here, so a forgotten field isn't worth another call.
        value = {
            "intent": "GENERAL_INQUIRY",
            "summary": "Answered the caller" if value["operation"] == "reply" else "Read a bank document",
            "unsure": False,
            "evidence_sufficient": value["operation"] == "reply",
            **value,
        }
    return Plan.model_validate(value)


def next_step(context: dict, event: dict) -> str | None:
    progress = context.get("progress")
    if event["kind"] == "DEADLINE":
        return "The run is ending. Close this case now, or reply if no case is needed."
    if not progress:
        return None
    if progress["unjudged_accounts"]:
        return f"The money moved on. Use freeze_trail again and also judge {progress['unjudged_accounts']}."
    step = f"All requests are finished. Close this case. Outcome so far: {progress['outcome_so_far']}."
    if "SUSPECT" not in context.get("verdicts", {}).values():
        step += " No account was judged SUSPECT: use REJECTED if the payment wasn't a theft, otherwise LOST."
    return step


def name_what_is_missing(plan: Plan) -> None:
    """A question to the caller means that a fact is missing, whatever the AI wrote in the other fields."""
    if plan.operation == "action" and plan.arguments.get("type") == "ASK_CALLER":
        plan.evidence_sufficient = False
        if not plan.evidence_gap.strip():
            plan.evidence_gap = str(plan.arguments.get("info", "an answer")).replace("_", " ").capitalize()


async def other_cases(db, case) -> list[dict]:
    """Other reports tonight, so that one theft becomes one case."""
    rows = (
        await db.scalars(
            select(Case).where(Case.run_uuid == case.run_uuid, Case.id != case.id).order_by(Case.created_at)
        )
    ).all()
    return [
        {
            "message_id": c.message_id,
            "from": c.context.get("message", {}).get("customer", {}).get("name"),
            "text": (c.context.get("message", {}).get("text") or "")[:220],
            "reported_refs": c.context.get("reported_refs", []),
            "amounts": [
                c.context["transfers"][r]["amount"]
                for r in c.context.get("reported_refs", [])
                if r in c.context.get("transfers", {})
            ],
            "status": c.status,
        }
        for c in rows
        if c.context.get("intent") != "GENERAL_INQUIRY" and c.status not in ("REPLIED", "LINKED")
    ]


async def investigate_step(state: State):
    async with Session() as db:
        case = await db.get(Case, state["case_uuid"])
        run = await db.get(Run, case.run_uuid)
        if (
            run.status == "ENDED"
            or case.status != "OPEN"
            and state["event"]["kind"] not in ("FREEZE_REVIEW", "RULE_CHANGE", "ACTION_RESULT")
        ):
            return {"done": True}
        context = dict(case.context)
        notices = (await db.scalars(select(Notice).where(Notice.bank == case.bank))).all()
        trail_banks = {a.get("bank") for a in context.get("accounts", {}).values()} - {None}
        corrections = (
            await db.execute(
                select(Correction, Case.context)
                .join(Case, Case.id == Correction.case_uuid)
                .where(Correction.bank.in_({case.bank, *trail_banks}), Correction.case_uuid != case.id)
                .order_by(Correction.created_at.desc())
                .limit(30)
            )
        ).all()
        corrections = relevant_corrections(corrections, context)
        # Corrections are bank-scoped advisory examples; never authority for bank actions.
        context["notices"] = [n.text for n in notices]
        context["corrections"] = [
            {"id": c.id, "explanation": c.explanation, "tags": [t for t in c.tags if not t.startswith("step:")]}
            for c in corrections
        ]
        context.setdefault("attachments_text", [])
        attachments = list(context.get("message", {}).get("attachments") or [])
        for update in context.get("updates", []):
            attachments.extend(update.get("attachments") or [])
        for result in context.get("results", {}).values():
            attachments.extend(result["result"].get("attachments") or [])
        # Metadata only. No file download/OCR until a specific evidence gap requires it.
        context["available_attachments"] = list({a["id"]: a for a in attachments}.values())
        store, changes = await get_rules(run.id)
        now = datetime.fromisoformat(state["event"]["at"])
        active = store.active(now, changes)
        context["other_cases"] = await other_cases(db, case)
        context["library"] = library(active, case.bank)
        context["next_step"] = next_step(context, state["event"])
        role = "triage" if state["iteration"] == 0 and not case.city_case_id else "decision"
        prior_steps = (
            await db.scalars(
                select(CaseStep)
                .where(CaseStep.case_uuid == case.id, CaseStep.kind.in_(["DECISION", "UNSURE"]))
                .order_by(CaseStep.created_at.desc())
                .limit(100)
            )
        ).all()
        saved = next(
            (
                step.data.get("plan")
                for step in prior_steps
                if step.data.get("event_n") == str(state["event"]["n"])
                and step.data.get("iteration") == state["iteration"]
                and step.data.get("plan")
            ),
            None,
        )
        if saved:
            plan = Plan.model_validate({"intent": context.get("intent", "UNCERTAIN"), **saved})
        else:
            await db.commit()  # No open transaction while the AI thinks.
            response = await router(role).ainvoke(
                [
                    SystemMessage(
                        content=SYSTEM
                        + "\nPlan schema: "
                        + json.dumps(Plan.model_json_schema())
                        + "\nNewAction schema: "
                        + json.dumps(NewAction.model_json_schema())
                        + "\nClose schema: "
                        + json.dumps(CloseCase.model_json_schema())
                        # Same text in every call of every case, so the provider's cache pays for it.
                        + "\nOfficial documents in force: "
                        + json.dumps(core_documents(active), ensure_ascii=False)
                    ),
                    HumanMessage(
                        content=json.dumps(
                            {
                                "more_documents": relevant_documents(active, context, state["event"]),
                                "context": view_for_ai(context),
                                "event": {
                                    k: v
                                    for k, v in state["event"].items()
                                    if state["event"]["kind"] != "MESSAGE" or k in ("kind", "at")
                                },
                            },
                            default=str,
                            ensure_ascii=False,
                        )
                    ),
                ],
                config={"callbacks": [PostgresCostCallback(run.id, case.id, role)]},
            )
            content = response.content
            if isinstance(content, list):
                content = "".join(c.get("text", "") for c in content if isinstance(c, dict))
            try:
                plan = parse_plan(content)
            except ValidationError as exc:
                fields = ", ".join(
                    ".".join(map(str, error["loc"])) or "response"
                    for error in exc.errors(include_input=False)
                )
                raise RuleViolation(f"Return a valid plan that matches the schema for {fields}.") from exc
        name_what_is_missing(plan)
        if context.get("intent") not in ("FRAUD_REPORT", "RELEASE_REQUEST"):
            context["intent"] = plan.intent
        if (
            plan.operation in ("account", "transfers", "transfer", "attachment")
            and not plan.evidence_gap.strip()
        ):
            raise RuleViolation("Name the specific missing fact before requesting additional evidence")
        if plan.operation == "attachment" and plan.evidence_sufficient:
            raise RuleViolation("Evidence is sufficient: skip surplus attachments and act")
        if not set(plan.influenced_correction_ids) <= {c.id for c in corrections}:
            raise RuleViolation("Correction influence references must come from retrieved examples")
        db.add(
            CaseStep(
                case_uuid=case.id,
                kind="UNSURE" if plan.unsure else "DECISION",
                summary=plan.summary,
                data={
                    "operation": plan.operation,
                    "arguments": plan.arguments,
                    "event_n": str(state["event"]["n"]),
                    "iteration": state["iteration"],
                    "plan": plan.model_dump(mode="json"),
                    "evidence_sufficient": plan.evidence_sufficient,
                    "evidence_gap": plan.evidence_gap,
                    "correction_context_ids": [c.id for c in corrections],
                    "influenced_correction_ids": plan.influenced_correction_ids,
                },
            )
        )
        case.set_context(context)
        await db.commit()
        args = plan.arguments
        op = plan.operation
        context.pop("last_validation_error", None)
        if op == "read_documents":
            wanted = [i for i in args.get("ids", []) if i in {d["id"] for d in active}][:3]
            if not wanted or set(wanted) <= set(context.get("requested_documents", [])):
                raise RuleViolation("Those documents are already here or don't exist. Answer with what is known.")
            context["requested_documents"] = [*context.get("requested_documents", []), *wanted]
            case.set_context(context)
            await db.commit()
            return {"iteration": state["iteration"] + 1, "done": False}
        if op == "freeze_trail":
            refs = [r for r in args.get("stolen_refs", []) if r in context.get("transfers", {})]
            if not refs:
                raise RuleViolation("stolen_refs must name payments from context.money_trail")
            verdicts = {**context.get("verdicts", {}), **args.get("verdicts", {})}
            if not set(verdicts.values()) <= {"SUSPECT", "HONEST_SHOP", "NORMAL"}:
                raise RuleViolation("Each verdict must be SUSPECT, HONEST_SHOP or NORMAL. Decide now.")
            on_trail = {
                n["account"]
                for n in context.get("money_trail", [])
                if n["stolen_ref"] in refs and n["account"] != "CASH"
            }
            if on_trail - set(verdicts):
                raise RuleViolation(f"Also judge these accounts: {sorted(on_trail - set(verdicts))}")
            nothing_new = (
                set(refs) == set(context.get("stolen_refs", []))
                and verdicts == context.get("verdicts")
                and set(context.get("reported_refs", [])) == set(context.get("considered_refs") or [])
            )
            context.update(
                intent="FRAUD_REPORT",
                stolen_refs=refs,
                verdicts=verdicts,
                reasons={**context.get("reasons", {}), **args.get("reasons", {})},
                considered_refs=context.get("reported_refs", []),
            )
            case.set_context(context)
            await db.commit()
            from app.agent.casework import advance

            working = await advance(case.id, state["event"]) == "WORKING"
            if nothing_new and not working:
                raise RuleViolation(
                    "These judgements are already saved and every request is finished. Do what next_step says."
                )
            return {"iteration": state["iteration"] + 1, "done": working}
        if op == "link":
            from app.agent.casework import link_case

            message = args.get("message", "")
            if problem := reply_problem(message, context, context["notices"]):
                raise RuleViolation(f"Rewrite the message: {problem}")
            case.set_context(context)
            await db.commit()
            await link_case(case.id, args.get("message_id", ""), message)
            return {"iteration": state["iteration"] + 1, "done": True}
        base = f"/v1/runs/{run.city_run_id}"
        if op == "attachment":
            file_id = args["file_id"]
            if file_id not in {a["id"] for a in attachments}:
                raise RuleViolation("File was not provided by this caller")
            page_start = args.get("page_start", 0)
            if not isinstance(page_start, int) or not 0 <= page_start < 25:
                raise RuleViolation("Invalid PDF page offset")
            cached = next(
                (
                    a
                    for a in context["attachments_text"]
                    if a["id"] == file_id and a.get("page_start", 0) == page_start
                ),
                None,
            )
            if cached:
                raise RuleViolation("These pages were already read; use the cached evidence")
            content = await city.request("GET", f"{base}/files/{file_id}", run_uuid=run.id, binary=True)
            try:
                text = await extract(
                    content, PostgresCostCallback(run.id, case.id, "vision_ocr"), page_start=page_start
                )
            except (RuntimeError, ValueError) as exc:
                text = f"Extraction unavailable: {exc}. This file is unverified."
                await record_error("OCR", str(exc), run.id)
            context["attachments_text"].append({"id": file_id, "page_start": page_start, "text": text})
            context.setdefault("evidence", []).append(file_id)
            case.set_context(context)
            await db.commit()
            return {"iteration": state["iteration"] + 1, "done": False}
        if op in ("account", "transfers", "transfer"):
            from urllib.parse import quote

            value = args["ref" if op == "transfer" else "account_id"]
            observation_key = f"{op}:{value}"
            if context.get("lookup_events", {}).get(observation_key) == str(
                state["event"]["n"]
            ) and not args.get("refresh_reason"):
                raise RuleViolation(
                    "Already fetched "
                    + observation_key
                    + ". Use context.observations. LIMITED histories omit counterpart account IDs: resolve a returned ref with operation transfer. Get an account record with operation account. Do not repeat unchanged lookups."
                )
            encoded = quote(value, safe="")
            path = (
                f"{base}/transfers/{encoded}"
                if op == "transfer"
                else f"{base}/accounts/{encoded}" + ("/transfers" if op == "transfers" else "")
            )
            result = await city.request("GET", path, run_uuid=run.id)
            context.setdefault("observations", {})[f"{op}:{value}"] = result
            context.setdefault("lookup_events", {})[observation_key] = str(state["event"]["n"])
            if op == "account":
                context.setdefault("accounts", {})[value] = result
                context.setdefault("evidence", []).append(value)
            if op == "transfer":
                context.setdefault("root_transfer_ref", result["ref"])
                context.setdefault("evidence", []).append(result["ref"])
                context.setdefault("transfers", {})[result["ref"]] = result
                existing = await db.scalar(
                    select(TransferGraph).where(
                        TransferGraph.case_uuid == case.id, TransferGraph.ref == result["ref"]
                    )
                )
                if not existing:
                    db.add(
                        TransferGraph(
                            case_uuid=case.id,
                            ref=result["ref"],
                            from_account=result["from_account"],
                            from_bank=result["from_bank"],
                            to_account=result["to_account"],
                            to_bank=result["to_bank"],
                            amount=result["amount"],
                            data=result,
                        )
                    )
            case.set_context(context)
            await db.commit()
            return {"iteration": state["iteration"] + 1, "done": False}
        if op == "action":
            try:
                args = NewAction.model_validate(args).model_dump(mode="json", exclude_none=True)
            except ValidationError as exc:
                raise RuleViolation("The action doesn't match the NewAction schema") from exc
            if args["type"] in ("REQUEST_FREEZE", "ESCALATE") and context.get("money_trail"):
                raise RuleViolation("Use freeze_trail. Code writes the freeze requests and the escalation.")
            if args["type"] == "RELEASE_FREEZE":
                from app.agent.casework import action_rows, case_rows

                sent = action_rows((await case_rows(db, case))[0])
                args = prepare_release(args, context, sent, case.message_id)
                if args is None:
                    return {"iteration": state["iteration"] + 1, "done": True}
                if args["type"] == "ASK_CALLER":
                    plan.evidence_sufficient = False
                    db.add(
                        CaseStep(
                            case_uuid=case.id,
                            kind="PLAN",
                            summary="Before a release, ask the owner where the money came from.",
                            data={"requests": [args]},
                        )
                    )
                    await db.commit()
            if args["type"] == "ASK_CALLER":
                from app.agent.casework import action_rows, case_rows
                from app.agent.money import asked

                if asked(action_rows((await case_rows(db, case))[0]), args["info"]):
                    raise RuleViolation(
                        f"{args['info']} was already asked. Decide with the answer, or without it if there is none."
                    )
            submissions = [args]
            observed = set(context.get("evidence", []))
            if args["type"] == "REQUEST_FREEZE":
                known_account = context.get("accounts", {}).get(args["account_id"])
                if known_account:
                    basis = sufficient_freeze_basis(
                        store,
                        args["basis"],
                        known_account["bank"],
                        args["amount"],
                        observed.intersection(args["evidence"]),
                        now,
                        changes,
                    )
                    if basis != args["basis"]:
                        previous_basis = args["basis"]
                        args["basis"] = basis
                        args["evidence"] = [e for e in args["evidence"] if e in observed]
                        db.add(
                            CaseStep(
                                case_uuid=case.id,
                                kind="RULE_SELECTION",
                                summary="Selected an in-force permanent freeze rule using already-collected evidence",
                                data={
                                    "proposed_basis": previous_basis,
                                    "selected_basis": basis,
                                    "evidence": args["evidence"],
                                },
                            )
                        )
                        await db.commit()
            if not set(args.get("evidence", [])) <= observed:
                raise RuleViolation(
                    "Unobserved evidence: use only context.evidence IDs. A MESSAGE is not ST evidence; obtain statements through ASK_CALLER when the bank requires one."
                )
            if args["type"] in ("REQUEST_FREEZE", "CONFIRM_FREEZE", "RELEASE_FREEZE"):
                if not plan.evidence_sufficient or plan.unsure:
                    raise RuleViolation(
                        "A money action requires a supported decision and sufficient evidence"
                    )
                current_clock = await city.request("GET", base, run_uuid=run.id)
                if current_clock["status"] != "RUNNING":
                    raise RuleViolation("City run is no longer running")
                now = datetime.fromisoformat(current_clock["at"])
                context["city_now"] = current_clock["at"]
                case.set_context(context)
                await db.commit()
                freeze = None
                if args["type"] != "REQUEST_FREEZE":
                    freeze = await db.scalar(
                        select(Freeze).where(
                            Freeze.run_uuid == run.id, Freeze.city_freeze_id == args["freeze_id"]
                        )
                    )
                    if not freeze:
                        if args["type"] != "RELEASE_FREEZE":
                            raise RuleViolation("Confirm only an observed, persisted freeze")
                        observed_freeze = next(
                            (
                                (a, f)
                                for a in context.get("accounts", {}).values()
                                for f in [*a.get("freezes", []), *a.get("own_freezes", [])]
                                if f["freeze_id"] == args["freeze_id"]
                            ),
                            None,
                        )
                        if not observed_freeze:
                            raise RuleViolation(
                                "Look up the frozen account first; release only a freeze ID returned in its bank record"
                            )
                        checked_account, original = observed_freeze
                        remote_freeze = await city.request(
                            "GET", f"{base}/freezes/{args['freeze_id']}", run_uuid=run.id
                        )
                        if remote_freeze["account_id"] != checked_account["account_id"]:
                            raise RuleViolation("Freeze/account mismatch")
                        freeze = Freeze(
                            run_uuid=run.id,
                            case_uuid=case.id,
                            city_freeze_id=args["freeze_id"],
                            account_id=checked_account["account_id"],
                            bank=checked_account["bank"],
                            amount=remote_freeze["amount"],
                            kind=remote_freeze["kind"],
                            status=remote_freeze["status"],
                            basis=remote_freeze.get("basis") or "EXTERNAL",
                            evidence=[],
                        )
                        db.add(freeze)
                        context["external_freeze_ids"] = list(
                            set(context.get("external_freeze_ids", []) + [freeze.city_freeze_id])
                        )
                        case.set_context(context)
                        await db.commit()
                account_id = args.get("account_id") or freeze.account_id
                account = context.get("accounts", {}).get(account_id)
                if not account:
                    raise RuleViolation("Account lookup required")
                # Structural protections are derived from records, never caller claims.
                court = any(f.get("basis") == "CN-04" for f in account.get("freezes", []))
                if args["type"] == "RELEASE_FREEZE":
                    otp, recent = verified_identity_factors(context, account_id)
                    identity = full_identity(
                        account,
                        context["message"]["customer"]["id"],
                        now,
                        otp=otp,
                        recent_activity=recent,
                        owned_accounts=context["message"]["customer"].get("accounts", []),
                    )
                    payments = [e for e in args["evidence"] if e.startswith("TX-")]
                    args["evidence"] = [
                        e
                        for e in args["evidence"]
                        if e not in payments or context["transfers"].get(e, {}).get("to_account") == account_id
                    ]
                    validate_release(
                        account["bank"],
                        account_id,
                        args["evidence"],
                        identity_verified=identity,
                        court_hold=court,
                    )
                    proof = await guard_release(
                        db,
                        run,
                        case,
                        context,
                        account_id,
                        args["freeze_id"],
                        [PostgresCostCallback(run.id, case.id, "release_check")],
                    )
                    db.add(
                        CaseStep(
                            case_uuid=case.id,
                            kind="RELEASE_CHECK",
                            summary=f"A second check agrees with the owner: {proof.get('why', '')}",
                            data=proof,
                        )
                    )
                else:
                    if args["type"] == "REQUEST_FREEZE":
                        if plan.target_assessment != "SUSPECT":
                            raise RuleViolation(
                                "A freeze requires a supported SUSPECT assessment. Protect HONEST_SHOP/NORMAL accounts; resolve uncertainty with a specific relevant check."
                            )
                        if account.get("type", "").upper() in (
                            "BUSINESS",
                            "SHOP",
                            "MERCHANT",
                            "AGENT",
                        ) and f"transfers:{account_id}" not in context.get("observations", {}):
                            raise RuleViolation(
                                "CN-03/agent protection: inspect the receiving business or agent's transfer history and genuine trade/supplier pattern before judging. A trace proves payment, not theft. Never freeze an honest seller's proceeds."
                            )
                    active_freezes = (
                        await db.scalars(select(Freeze).where(Freeze.case_uuid == case.id))
                    ).all()
                    linked = [
                        t
                        for t in context.get("transfers", {}).values()
                        if t["to_account"] == account_id and t["ref"] in args["evidence"]
                    ]
                    if not linked:
                        raise RuleViolation("TX evidence must reach the freeze account")
                    if args.get("amount", freeze.amount if freeze else 0) > sum(t["amount"] for t in linked):
                        raise RuleViolation("Freeze exceeds traced funds")
                    checked = {**args, "amount": args.get("amount", freeze.amount if freeze else 1)}
                    if (
                        account["bank"] == "DOEL"
                        and args["type"] == "REQUEST_FREEZE"
                        and args["basis"] == "DW-C11"
                    ):
                        submissions = [
                            {**args, "amount": amount} for amount in split_amount("DOEL", args["amount"])
                        ]
                        checked["amount"] = submissions[0]["amount"]
                    validate_freeze(
                        store,
                        checked,
                        account,
                        now,
                        changes=changes,
                        existing=[] if freeze else [{"account_id": f.account_id} for f in active_freezes],
                        court_hold=court,
                        honest_shop=plan.target_assessment == "HONEST_SHOP",
                        verified_evidence=observed,
                    )
            if plan.evidence_sufficient:
                db.add(
                    CaseStep(
                        case_uuid=case.id,
                        kind="EVIDENCE_SUFFICIENT",
                        summary=plan.summary,
                        data={
                            "used_evidence": args.get("evidence", []),
                            "unread_attachments": [
                                a["id"]
                                for a in attachments
                                if a["id"] not in {f["id"] for f in context["attachments_text"]}
                            ],
                        },
                    )
                )
                await db.commit()
            for index, submission in enumerate(submissions):
                await submit_action(
                    case.id, submission, f"event:{state['event']['n']}:step:{state['iteration']}:part:{index}"
                )
        elif op == "reply":
            unfinished = (
                case.city_case_id
                or context.get("intent") == "RELEASE_REQUEST"
                or context.get("intent") == "FRAUD_REPORT"
                and (context.get("money_trail") or context["message"].get("transfer_ref"))
            )
            if unfinished:
                raise RuleViolation(
                    "This financial investigation needs ASK_CALLER for missing evidence and its ST ID, or close with a supported outcome. Direct replies cannot gather evidence or finish a release."
                )
            message = checked_message(args.get("message", ""), context, active, state)
            await city.request(
                "POST", f"{base}/messages/{case.message_id}/reply", run_uuid=run.id, body={"message": message}
            )
            case.status = "REPLIED"
            db.add(CaseStep(case_uuid=case.id, kind="REPLY", summary=message, data={}))
        elif op == "close":
            if case.status != "OPEN":
                return {"iteration": state["iteration"] + 1, "done": True}
            try:
                payload = CloseCase.model_validate(args).model_dump(mode="json")
            except ValidationError as exc:
                raise RuleViolation("close needs outcome, message_to_caller, report_to_bank, evidence") from exc
            if not set(payload["evidence"]) <= set(context.get("evidence", [])):
                raise RuleViolation("Unobserved evidence")
            pending = await db.scalar(
                select(Action).where(Action.case_uuid == case.id, Action.status != "DONE")
            )
            if pending and state["event"]["kind"] != "DEADLINE":
                raise RuleViolation("Cannot close with pending actions")
            from app.agent.casework import case_rows, close_case, freeze_rows
            from app.agent.money import outcome

            rows = freeze_rows((await case_rows(db, case))[1])
            result, _, held_now = outcome(context, rows)
            if context.get("stolen_refs") and payload["outcome"] in ("RECOVERED", "PARTIAL", "LOST"):
                payload["outcome"] = result
            elif payload["outcome"] in ("RECOVERED", "PARTIAL") or held_now and payload["outcome"] == "LOST":
                if not context.get("stolen_refs"):
                    raise RuleViolation("No stolen payment was followed: freeze_trail decides the recovery")
            if payload["outcome"] == "RELEASED" and not any(f["status"] == "RELEASED" for f in rows):
                external = await db.scalar(
                    select(Freeze).where(Freeze.case_uuid == case.id, Freeze.status == "RELEASED")
                )
                if not external:
                    raise RuleViolation("Nothing was released. Use RELEASE_FREEZE first or RELEASE_REFUSED")
            if payload["outcome"] in ("RECOVERED", "PARTIAL") and not context.get("stolen_refs"):
                held = (
                    await db.scalars(
                        select(Freeze).where(
                            Freeze.case_uuid == case.id, Freeze.status == "ACTIVE", Freeze.kind == "PERMANENT"
                        )
                    )
                ).all()
                total_held = sum(f.amount for f in held)
                if not total_held:
                    raise RuleViolation(
                        "Cannot report recovery without a permanent active freeze. Confirm temporary freezes before closing."
                    )
                root = context.get("transfers", {}).get(
                    context.get("message", {}).get("transfer_ref") or context.get("root_transfer_ref")
                )
                if payload["outcome"] == "RECOVERED" and root and total_held < root["amount"]:
                    raise RuleViolation(
                        "Only part of the traced amount is permanently frozen; report PARTIAL or continue tracing."
                    )
            payload["message_to_caller"] = checked_message(
                payload["message_to_caller"], context, active, state, rows
            )
            await ensure_city_case(db, run, case)
            held = [f for f in rows if f["status"] in ("ACTIVE", "UNDER_REVIEW")]
            if held and state["event"]["kind"] != "DEADLINE":
                # CN-01 6: a rule change can undo a freeze, and a closed case can't confirm it again.
                # Tell the caller now, keep watch, and close just before the run ends.
                if not context.get("ready_close"):
                    await city.request(
                        "POST",
                        f"{base}/messages/{case.message_id}/reply",
                        run_uuid=run.id,
                        body={"message": payload["message_to_caller"]},
                    )
                    db.add(
                        CaseStep(
                            case_uuid=case.id,
                            kind="MONEY_HELD",
                            summary="The money is held and the caller was told. The case stays open so that "
                            "the freeze can be confirmed again if a bank changes its rule tonight.",
                            data={"message_to_caller": payload["message_to_caller"]},
                        )
                    )
                context["ready_close"] = payload
            else:
                case.set_context(context)
                await db.commit()
                await close_case(case.id, payload)
                return {"iteration": state["iteration"] + 1, "done": True}
        case.set_context(context)
        await db.commit()
        return {"iteration": state["iteration"] + 1, "done": True}


def checked_message(text: str, context: dict, active, state, freezes=()) -> str:
    """Send the AI's words only if they are private and every number has a source."""
    from app.agent.casework import SAFE_REPLY

    extra = relevant_documents(active, context, state["event"])
    sources = [*context.get("notices", []), *(d["text"] for d in [*core_documents(active), *extra])]
    refs = context.get("reported_refs", []) + context.get("stolen_refs", [])
    amounts = [context["transfers"][r]["amount"] for r in refs if r in context.get("transfers", {})]
    held = [f["amount"] for f in freezes if f["status"] == "ACTIVE"]
    # An owner may hear their own balance and what is frozen in their own account (CN-02 2.1).
    for account in context["message"].get("customer", {}).get("accounts", []):
        record = context.get("accounts", {}).get(account, {})
        amounts += [f["amount"] for f in record.get("freezes") or [] if f.get("amount")]
        if record.get("balance") is not None:
            amounts.append(record["balance"])
    amounts += [*held, sum(held), sum(amounts), max(0, sum(amounts) - sum(held))]
    problem = reply_problem(text, context, sources, amounts)
    if not problem:
        return text
    if context.get("message_blocks", 0) >= 2:
        return SAFE_REPLY
    context["message_blocks"] = context.get("message_blocks", 0) + 1
    raise MessageProblem(f"Rewrite the message to the caller: {problem}", context["message_blocks"])


class MessageProblem(RuleViolation):
    def __init__(self, text, count):
        super().__init__(text)
        self.count = count


async def investigate(state: State):
    try:
        return await investigate_step(state)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 409 and exc.response.json().get("error") == "RUN_FINISHED":
            return {"iteration": state["iteration"] + 1, "done": True}
        raise
    except RuleViolation as exc:
        async with Session.begin() as db:
            case = await db.get(Case, state["case_uuid"])
            blocks = case.context.get("blocks", 0) + 1
            case.set_context({**case.context, "last_validation_error": str(exc), "blocks": blocks})
            if isinstance(exc, MessageProblem):
                case.set_context({**case.context, "message_blocks": exc.count})
            db.add(CaseStep(case_uuid=case.id, kind="VALIDATION_BLOCK", summary=str(exc), data={}))
        return {"iteration": state["iteration"] + 1, "done": False}


def build_graph(checkpointer):
    graph = StateGraph(State)
    graph.add_node("investigate", investigate)
    graph.add_edge(START, "investigate")
    graph.add_conditional_edges(
        "investigate", lambda s: END if s["done"] or s["iteration"] >= 8 else "investigate"
    )
    return graph.compile(checkpointer=checkpointer)
