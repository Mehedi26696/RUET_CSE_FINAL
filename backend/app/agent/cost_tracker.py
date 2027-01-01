from datetime import UTC, datetime

from langchain_core.callbacks import AsyncCallbackHandler

from app.config import settings
from app.db.models import LLMUsage
from app.db.session import Session

PEAK_HOURS_UTC = ((1, 4), (6, 10))  # Monday to Friday, except Chinese public holidays


def is_peak(at: datetime) -> bool:
    if at.weekday() > 4 or at.date().isoformat() in settings().llm_holidays:
        return False
    return any(start <= at.hour < end for start, end in PEAK_HOURS_UTC)


def call_cost(rates: dict, incoming: int, cached: int, outgoing: int, at: datetime) -> float:
    """`input` and `output` are peak prices. Cached input and off-peak hours cost less."""
    cached_rate = rates.get("cached_input", rates["input"])
    total = (incoming - cached) * rates["input"] + cached * cached_rate + outgoing * rates["output"]
    return total / 1_000_000 * (1 if is_peak(at) else rates.get("off_peak", 1))


class PostgresCostCallback(AsyncCallbackHandler):
    raise_error = True

    def __init__(self, run_uuid, case_uuid, role):
        self.run_uuid, self.case_uuid, self.role = run_uuid, case_uuid, role

    async def on_llm_end(self, response, **kwargs):
        if self.role == "graph":
            return  # Child invocations supply their task role and persist exactly once.
        async with Session.begin() as db:
            for batch in response.generations:
                for generation in batch:
                    message = getattr(generation, "message", None)
                    meta = getattr(message, "response_metadata", {}) or {}
                    usage = getattr(message, "usage_metadata", None) or meta.get("token_usage") or {}
                    model = (
                        meta.get("model_name")
                        or meta.get("model")
                        or (response.llm_output or {}).get("model_name")
                        or "unknown"
                    )
                    incoming = usage.get("input_tokens", usage.get("prompt_tokens", 0))
                    outgoing = usage.get("output_tokens", usage.get("completion_tokens", 0))
                    raw = (response.llm_output or {}).get("token_usage") or meta.get("token_usage") or {}
                    cached = (
                        (usage.get("input_token_details") or {}).get("cache_read")
                        or raw.get("prompt_cache_hit_tokens")
                        or 0
                    )
                    pricing = settings().model_pricing_per_1m
                    rates = pricing.get(model) or next(
                        (value for name, value in pricing.items() if name.casefold() == model.casefold()),
                        None,
                    )
                    cost = (
                        call_cost(rates, incoming, min(cached, incoming), outgoing, datetime.now(UTC))
                        if rates
                        else None
                    )
                    db.add(
                        LLMUsage(
                            run_uuid=self.run_uuid,
                            case_uuid=self.case_uuid,
                            task_role=self.role,
                            model_name=model,
                            input_tokens=incoming,
                            output_tokens=outgoing,
                            cost_usd=cost,
                        )
                    )
