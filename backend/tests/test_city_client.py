import time

import httpx
import pytest

from app.city_client.client import CityClient, RateLimiter, action_key


async def test_limiter():
    limiter = RateLimiter(9)
    start = time.monotonic()
    for _ in range(4):
        await limiter.acquire()
    assert time.monotonic() - start >= 0.32


async def test_retry_preserves_action_key(monkeypatch):
    calls, errors = [], []

    async def log(*args, **kwargs):
        errors.append(args)

    monkeypatch.setattr("app.city_client.client.record_error", log)

    def handler(request):
        calls.append(request.headers.get("Idempotency-Key"))
        return httpx.Response(
            504 if len(calls) == 1 else 202,
            json={"action_id": "A-test", "ready_at": "2027-01-01T23:00:00+06:00"},
        )

    client = CityClient(httpx.MockTransport(handler))
    try:
        await client.request(
            "POST", "/v1/runs/test/cases/test/actions", key="stable", body={"type": "LIST_REQUESTS"}
        )
        assert calls == ["stable", "stable"]
        assert errors
        with pytest.raises(ValueError):
            await client.request("GET", "https://untrusted.invalid/steal-key")
    finally:
        await client.close()


def test_deterministic_key():
    assert action_key("r", "c", "op", {"a": 1, "b": 2}) == action_key("r", "c", "op", {"b": 2, "a": 1})
    assert action_key("r", "c", "op", {}) != action_key("r2", "c", "op", {})
