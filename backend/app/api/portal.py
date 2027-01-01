from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.agent.currency import cost_bdt, exchange_metadata
from app.agent.text import mask_for_bank
from app.api.auth import require_approved_bank
from app.api.records import attention, case_cost, freeze_list, linked_cases
from app.db.models import Case, CaseStep, Correction, Document, Freeze, LLMUsage, Notice, Run, TransferGraph
from app.db.session import Session

router = APIRouter(prefix="/api/portal", tags=["Bank portal"])


async def visible_case_ids(db, bank):
    hops = select(TransferGraph.case_uuid).where(
        or_(TransferGraph.from_bank == bank, TransferGraph.to_bank == bank)
    )
    freezes = select(Freeze.case_uuid).where(Freeze.bank == bank)
    return select(Case.id).where(or_(Case.bank == bank, Case.id.in_(hops), Case.id.in_(freezes)))


async def check_case(db, case_uuid, bank):
    query = await visible_case_ids(db, bank)
    if not await db.scalar(select(Case).where(Case.id == case_uuid, Case.id.in_(query))):
        raise HTTPException(404, "Case not found")
    return await db.get(Case, case_uuid)


def masked_hop(hop, bank):
    return {
        "id": hop.id,
        "ref": hop.ref if bank in (hop.from_bank, hop.to_bank) else "masked",
        "from_account": hop.from_account if hop.from_bank == bank else f"{hop.from_bank} · private",
        "from_bank": hop.from_bank,
        "to_account": hop.to_account if hop.to_bank == bank else f"{hop.to_bank} · private",
        "to_bank": hop.to_bank,
        "amount": hop.amount,
    }


def case_progress(case):
    """What is stolen and held so far, and whether the case is only kept open to guard the freeze."""
    progress = case.context.get("progress") or {}
    return {
        "stolen": progress.get("stolen", 0),
        "held": progress.get("held_permanently", 0),
        "guarding_freeze": case.status == "OPEN" and bool(case.context.get("ready_close")),
    }


def timeline(case, steps, bank=None):
    """Every step with its reason, evidence and doubts. An officer doesn't see other banks' details."""

    def show(value):
        value = str(value)
        return mask_for_bank(value, case.context, bank) if bank else value

    shown = []
    for step in steps:
        data = step.data or {}
        plan = data.get("plan") or {}
        arguments = plan.get("arguments") or data.get("arguments") or {}
        evidence = data.get("evidence") or data.get("used_evidence") or arguments.get("evidence") or []
        evidence += [e for r in data.get("requests", []) for e in r.get("evidence", []) if e not in evidence]
        reasons = {**(arguments.get("reasons") or {})}
        shown.append(
            {
                "id": step.id,
                "kind": step.kind,
                "summary": show(step.summary),
                "operation": data.get("operation"),
                "reasons": [
                    show(f"{account}: {(arguments.get('verdicts') or {}).get(account, '')}. {why}")
                    for account, why in reasons.items()
                ],
                "evidence": [show(e) for e in evidence],
                "basis": sorted(
                    {r["basis"] for r in data.get("requests", []) if r.get("basis")}
                    | ({arguments["basis"]} if arguments.get("basis") else set())
                ),
                "uncertain": show(data["evidence_gap"]) if data.get("evidence_gap") else None,
                "result": show(data.get("reason") or data.get("status") or "")
                if step.kind == "ACTION_RESULT"
                else None,
                "message_to_caller": show(data["message_to_caller"]) if data.get("message_to_caller") else None,
                "created_at": step.created_at,
                "correction_influenced": bool(data.get("influenced_correction_ids")),
            }
        )
    return shown


@router.get("/cases")
async def cases(user=Depends(require_approved_bank)):
    async with Session() as db:
        ids = await visible_case_ids(db, user.bank)
        rows = (
            await db.scalars(select(Case).where(Case.id.in_(ids)).order_by(Case.created_at.desc()).limit(200))
        ).all()
        runs = dict((await db.execute(select(Run.id, Run.city_run_id))).all())
        flags = await attention(db, rows)
        result = []
        for case in rows:
            cost = await db.scalar(select(func.sum(LLMUsage.cost_usd)).where(LLMUsage.case_uuid == case.id))
            unknown = await db.scalar(
                select(func.count())
                .select_from(LLMUsage)
                .where(LLMUsage.case_uuid == case.id, LLMUsage.cost_usd.is_(None))
            )
            result.append(
                {
                    "id": case.id,
                    "city_case_id": case.city_case_id,
                    "bank": case.bank,
                    "status": case.status,
                    "created_at": case.created_at,
                    "estimated_cost_usd": float(cost or 0),
                    "estimated_cost_bdt": cost_bdt(cost),
                    **exchange_metadata(),
                    "cost_incomplete": bool(unknown),
                    "message_id": case.message_id if case.bank == user.bank else None,
                    "message": case.context.get("message", {}).get("text") if case.bank == user.bank else None,
                    "run": runs.get(case.run_uuid),
                    "progress": case_progress(case),
                    "flags": flags[case.id],
                }
            )
        return result


@router.get("/cases/{case_uuid}")
async def case_detail(case_uuid: str, user=Depends(require_approved_bank)):
    async with Session() as db:
        case = await check_case(db, case_uuid, user.bank)
        hops = (await db.scalars(select(TransferGraph).where(TransferGraph.case_uuid == case.id))).all()
        freezes = (
            await db.scalars(select(Freeze).where(Freeze.case_uuid == case.id, Freeze.bank == user.bank))
        ).all()
        steps = (
            await db.scalars(
                select(CaseStep).where(CaseStep.case_uuid == case.id).order_by(CaseStep.created_at)
            )
        ).all()
        own_accounts = [a for a in case.context.get("accounts", {}).values() if a["bank"] == user.bank]
        visible = await visible_case_ids(db, user.bank)
        return {
            "id": case.id,
            "status": case.status,
            "city_case_id": case.city_case_id,
            "message": (
                case.context.get("message", {}).get("text") if case.bank == user.bank else None
            ),
            "progress": case_progress(case),
            "timeline": timeline(case, steps, user.bank),
            "accounts": own_accounts,
            "hops": [
                {
                    **masked_hop(h, user.bank),
                    "status": next(
                        (
                            f.status
                            for f in (
                                await db.scalars(
                                    select(Freeze).where(
                                        Freeze.case_uuid == case.id, Freeze.account_id == h.to_account
                                    )
                                )
                            ).all()
                            if f.status == "ACTIVE"
                        ),
                        "TRACED",
                    ),
                }
                for h in hops
            ],
            "linked_cases": await linked_cases(db, case, visible),
            "cost": await case_cost(db, case.id),
            "freezes": [
                {
                    "id": f.city_freeze_id,
                    "account_id": f.account_id,
                    "amount": f.amount,
                    "status": f.status,
                    "kind": f.kind,
                    "basis": f.basis,
                }
                for f in freezes
            ],
        }


@router.get("/freezes")
async def freezes(user=Depends(require_approved_bank)):
    async with Session() as db:
        return await freeze_list(db, user.bank)


@router.get("/documents")
async def documents(user=Depends(require_approved_bank)):
    async with Session() as db:
        rows = (
            await db.scalars(
                select(Document).where(Document.scope == "BASE", Document.issuer.in_([user.bank, "CITY"]))
            )
        ).all()
        return [r.data for r in rows]


class NoticeBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/notices")
async def notices(user=Depends(require_approved_bank)):
    async with Session() as db:
        rows = (
            await db.scalars(
                select(Notice).where(Notice.bank == user.bank).order_by(Notice.created_at.desc())
            )
        ).all()
        return [{"id": n.id, "text": n.text, "created_at": n.created_at} for n in rows]


@router.post("/notices", status_code=201)
async def add_notice(body: NoticeBody, user=Depends(require_approved_bank)):
    async with Session.begin() as db:
        notice = Notice(bank=user.bank, text=body.text)
        db.add(notice)
        await db.flush()
        return {"id": notice.id, "text": notice.text}


@router.put("/notices/{notice_id}")
async def update_notice(notice_id: str, body: NoticeBody, user=Depends(require_approved_bank)):
    async with Session.begin() as db:
        notice = await db.scalar(select(Notice).where(Notice.id == notice_id, Notice.bank == user.bank))
        if not notice:
            raise HTTPException(404, "Notice not found")
        notice.text = body.text
        return {"id": notice.id, "text": notice.text}


@router.delete("/notices/{notice_id}")
async def delete_notice(notice_id: str, user=Depends(require_approved_bank)):
    async with Session.begin() as db:
        notice = await db.scalar(select(Notice).where(Notice.id == notice_id, Notice.bank == user.bank))
        if not notice:
            raise HTTPException(404, "Notice not found")
        await db.delete(notice)
        return {"ok": True}


class CorrectionBody(BaseModel):
    explanation: str = Field(min_length=8, max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=20)


@router.post("/cases/{case_uuid}/corrections", status_code=201)
async def correct(case_uuid: str, body: CorrectionBody, user=Depends(require_approved_bank)):
    async with Session.begin() as db:
        await check_case(db, case_uuid, user.bank)
        correction = Correction(
            bank=user.bank, case_uuid=case_uuid, explanation=body.explanation, tags=body.tags
        )
        db.add(correction)
        await db.flush()
        return {"id": correction.id}
