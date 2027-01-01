"""Facts about cases that both the admin panel and the bank portal show."""

from sqlalchemy import func, select

from app.agent.currency import cost_bdt
from app.db.models import Case, CaseStep, Freeze, LLMUsage, Run, TransferGraph


async def run_names(db) -> dict[str, str]:
    """The name to show for each run. Two cities can both have an R-7, and their cases must not mix."""
    busy = set(await db.scalars(select(Case.run_uuid).distinct()))
    used, names = {}, {}
    for run_id, name in (await db.execute(select(Run.id, Run.city_run_id).order_by(Run.created_at))).all():
        names[run_id] = name
        if run_id in busy:
            used[name] = used.get(name, 0) + 1
            if used[name] > 1:
                names[run_id] = f"{name} ({used[name]})"
    return names


def suspect_accounts(case: Case, hops) -> set[str]:
    """Where this case's stolen money went. In a release request, the account that holds frozen money."""
    context = case.context
    verdicts = context.get("verdicts", {})
    own = set(context.get("message", {}).get("customer", {}).get("accounts", []))
    found = {h.to_account for h in hops if h.to_account != "CASH" and h.to_account not in own}
    found = {a for a in found if verdicts.get(a) not in ("HONEST_SHOP", "NORMAL")}
    if context.get("intent") == "RELEASE_REQUEST" and context.get("frozen_money"):
        found |= own
    return found


async def linked_cases(db, case: Case, visible=None) -> list[dict]:
    """Other cases of this run whose stolen money reached the same account, or that report the same theft."""
    query = select(Case).where(Case.run_uuid == case.run_uuid).order_by(Case.created_at)
    cases = (await db.scalars(query)).all()
    allowed = None if visible is None else set((await db.scalars(visible)).all())
    hops = {}
    for hop in await db.scalars(
        select(TransferGraph).join(Case, Case.id == TransferGraph.case_uuid).where(Case.run_uuid == case.run_uuid)
    ):
        hops.setdefault(hop.case_uuid, []).append(hop)
    mine = suspect_accounts(case, hops.get(case.id, []))
    links = []
    for other in cases:
        if other.id == case.id or allowed is not None and other.id not in allowed:
            continue
        shared = sorted(mine & suspect_accounts(other, hops.get(other.id, [])))
        same_theft = other.id == case.context.get("linked_to") or other.context.get("linked_to") == case.id
        if shared or same_theft:
            links.append(
                {
                    "id": other.id,
                    "city_case_id": other.city_case_id,
                    "bank": other.bank,
                    "status": other.status,
                    "accounts": shared,
                    "same_theft": same_theft,
                    "release_request": other.context.get("intent") == "RELEASE_REQUEST",
                }
            )
    return links


async def attention(db, cases) -> dict[str, list[str]]:
    """What an officer should look at first: URGENT while money can still be lost, UNSURE after a doubt."""
    ids = [c.id for c in cases]
    unsure = set(
        await db.scalars(select(CaseStep.case_uuid).where(CaseStep.case_uuid.in_(ids), CaseStep.kind == "UNSURE"))
    )
    shaky = set(
        await db.scalars(
            select(Freeze.case_uuid).where(
                Freeze.case_uuid.in_(ids),
                (Freeze.status == "UNDER_REVIEW") | ((Freeze.status == "ACTIVE") & (Freeze.kind == "TEMPORARY")),
            )
        )
    )
    flags = {}
    for case in cases:
        progress = case.context.get("progress") or {}
        loose = progress.get("stolen", 0) > progress.get("held_permanently", 0)
        flags[case.id] = [
            *(["URGENT"] if case.status == "OPEN" and (loose or case.id in shaky) else []),
            *(["UNSURE"] if case.id in unsure else []),
        ]
    return flags


async def case_cost(db, case_uuid: str) -> dict:
    cost = float(await db.scalar(select(func.sum(LLMUsage.cost_usd)).where(LLMUsage.case_uuid == case_uuid)) or 0)
    return {"usd": cost, "bdt": cost_bdt(cost)}


async def freeze_list(db, bank: str | None = None) -> list[dict]:
    query = (
        select(Freeze, Case.city_case_id)
        .join(Case, Case.id == Freeze.case_uuid)
        .order_by(Freeze.created_at.desc())
        .limit(300)
    )
    if bank:
        query = query.where(Freeze.bank == bank)
    names = await run_names(db)
    return [
        {
            "id": f.id,
            "freeze_id": f.city_freeze_id,
            "account_id": f.account_id,
            "bank": f.bank,
            "amount": f.amount,
            "kind": f.kind,
            "status": f.status,
            "basis": f.basis,
            "case_uuid": f.case_uuid,
            "city_case_id": case_id,
            "run": names.get(f.run_uuid),
        }
        for f, case_id in (await db.execute(query)).all()
    ]
