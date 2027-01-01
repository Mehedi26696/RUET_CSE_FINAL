from langchain_core.callbacks import AsyncCallbackHandler

from app.config import settings
from app.db.models import LLMUsage
from app.db.session import Session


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
                    pricing = settings().model_pricing_per_1m
                    rates = pricing.get(model) or next(
                        (value for name, value in pricing.items() if name.casefold() == model.casefold()),
                        None,
                    )
                    cost = (
                        (incoming * rates["input"] + outgoing * rates["output"]) / 1_000_000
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
