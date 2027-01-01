"""One lock per case: cases run side by side, and the steps of one case never overlap."""

import asyncio
from collections import defaultdict

_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
AI_SLOTS = asyncio.Semaphore(8)


def case_lock(run_uuid: str, message_id: str) -> asyncio.Lock:
    return _locks[f"{run_uuid}:{message_id}"]


def forget_run(run_uuid: str) -> None:
    for key in [k for k, lock in _locks.items() if k.startswith(run_uuid) and not lock.locked()]:
        del _locks[key]
