from decimal import Decimal

from app.config import settings


def cost_bdt(cost_usd) -> float:
    """BDT is an indicative display conversion; recorded USD remains authoritative."""
    return float(Decimal(str(cost_usd or 0)) * Decimal(str(settings().usd_to_bdt)))


def exchange_metadata() -> dict:
    return {"usd_to_bdt": settings().usd_to_bdt, "exchange_rate_as_of": settings().usd_to_bdt_as_of}
