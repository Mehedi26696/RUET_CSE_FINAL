import asyncio
import hashlib
import json
import time
from collections import defaultdict
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.db.models import ErrorLog, Run
from app.db.session import Session
from app.logging_config import redact


class RateLimiter:
    """Capacity one, replenished at 9/s: avoids a burst exceeding a rolling limit."""

    def __init__(self, rate=9):
        self.interval = 1 / rate
        self.next_at = 0.0
        self.lock = asyncio.Lock()

    async def acquire(self):
        async with self.lock:
            await asyncio.sleep(max(0, self.next_at - time.monotonic()))
            self.next_at = time.monotonic() + self.interval


def action_key(run_uuid: str, case_uuid: str, operation: str, payload: dict) -> str:
    return hashlib.sha256(
        json.dumps([run_uuid, case_uuid, operation, payload], sort_keys=True).encode()
    ).hexdigest()


async def record_error(category, message, run_uuid=None, data=None):
    async with Session.begin() as db:
        if run_uuid and not await db.get(Run, run_uuid):
            data = {**(data or {}), "removed_run_uuid": run_uuid}
            run_uuid = None
        db.add(
            ErrorLog(
                category=category,
                message=redact(str(message)),
                run_uuid=run_uuid,
                data=json.loads(redact(json.dumps(data or {}, default=str))),
            )
        )


class CityClient:
    def __init__(self, transport=None):
        self.http = httpx.AsyncClient(
            base_url=settings().city_url.rstrip("/"),
            headers={"Authorization": f"Bearer {settings().city_key.get_secret_value()}"},
            timeout=httpx.Timeout(8, connect=3),
            transport=transport,
            follow_redirects=False,
        )
        self.limiters = defaultdict(RateLimiter)

    async def close(self):
        await self.http.aclose()

    async def request(self, method, path, *, run_uuid=None, key=None, body=None, params=None, binary=False):
        # Attachment URLs are untrusted; credentials must never leave CITY_URL.
        if not path.startswith("/v1/") or urlparse(path).netloc or ".." in path:
            raise ValueError("Only official relative /v1/ City paths are allowed")
        headers = {"Idempotency-Key": key} if key else {}
        for attempt in range(5):
            await self.limiters[run_uuid or "documents"].acquire()
            try:
                response = await self.http.request(method, path, json=body, params=params, headers=headers)
            except httpx.TransportError as exc:
                await record_error("CITY_TRANSPORT", type(exc).__name__, run_uuid)
                # Unsafe POSTs cannot be retried without an idempotency key.
                if method != "GET" and not key:
                    raise
                if attempt == 4:
                    raise
                await asyncio.sleep(min(2, 0.15 * 2**attempt))
                continue
            if response.status_code in (429, 503, 504):
                await record_error(f"CITY_{response.status_code}", response.text, run_uuid)
                if response.status_code == 504 and (body or {}).get("type") == "REQUEST_FREEZE":
                    response.raise_for_status()  # It may have worked: the caller checks LIST_REQUESTS.
                if attempt < 4 and (method == "GET" or key or response.status_code in (429, 503)):
                    await asyncio.sleep(min(2, 0.15 * 2**attempt))
                    continue
            response.raise_for_status()
            return response.content if binary else response.json()
        raise RuntimeError("City retry budget exhausted")


city = CityClient()
