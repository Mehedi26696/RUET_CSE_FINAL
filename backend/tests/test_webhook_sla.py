import os
import time
import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from app.db.models import Event, Run
from app.db.session import Session, engine
from app.events.webhook import persist_event, router

# Shared CI machines pause at random, so only our own machines hold the strict limit.
ACK_LIMIT = 0.5 if os.getenv("CI") else 0.1


async def test_connection_check_and_auth():
    app = FastAPI()
    app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        payload = {"kind": "CONNECTION_CHECK", "run_id": "R-0", "n": 0, "at": "2027-01-01T23:00:00+06:00"}
        assert (await client.post("/events", json=payload)).status_code == 401
        start = time.perf_counter()
        response = await client.post(
            "/events", json=payload, headers={"Authorization": "Bearer test-city-key"}
        )
        assert response.status_code == 200
        assert time.perf_counter() - start < ACK_LIMIT


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE"), reason="Set TEST_DATABASE=1 with a migrated project Postgres"
)
async def test_durable_dedupe():
    app = FastAPI()
    app.include_router(router)
    run_id = f"pytest-{uuid.uuid4()}"
    payload = {
        "kind": "BANK_JOINED",
        "run_id": run_id,
        "n": 1,
        "at": "2027-01-01T23:00:00+06:00",
        "bank": "BCB",
        "name": "Byte City Bank",
        "token": "token",
    }
    # Warm the pool so this measures ACK work rather than TCP setup.
    async with Session() as db:
        await db.execute(select(1))
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            for _ in range(2):
                start = time.perf_counter()
                response = await client.post(
                    "/events", json=payload, headers={"Authorization": "Bearer test-city-key"}
                )
                assert response.status_code == 200
                assert time.perf_counter() - start < ACK_LIMIT
        async with Session() as db:
            run = await db.scalar(select(Run).where(Run.city_run_id == run_id))
            assert len((await db.scalars(select(Event).where(Event.run_uuid == run.id))).all()) == 1
    finally:
        async with Session.begin() as db:
            ids = select(Run.id).where(Run.city_run_id == run_id)
            await db.execute(delete(Event).where(Event.run_uuid.in_(ids)))
            await db.execute(delete(Run).where(Run.city_run_id == run_id))
        await engine.dispose()


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")
async def test_reused_city_id_with_new_join_token_is_isolated():
    run_id = f"pytest-generation-{uuid.uuid4()}"
    first = {
        "kind": "BANK_JOINED",
        "run_id": run_id,
        "n": 1,
        "at": "2027-01-01T23:00:00+06:00",
        "bank": "BCB",
        "name": "Byte City Bank",
        "token": "first-generation-token",
    }
    try:
        old_id = await persist_event(first)
        new_id = await persist_event({**first, "token": "second-generation-token"})
        assert old_id != new_id
        assert await persist_event(first) == old_id  # Late old retry must not enter the new run.
        async with Session() as db:
            old = await db.get(Run, old_id)
            assert old.status == "ENDED"
    finally:
        async with Session.begin() as db:
            ids = select(Run.id).where(Run.city_run_id == run_id)
            await db.execute(delete(Event).where(Event.run_uuid.in_(ids)))
            await db.execute(delete(Run).where(Run.city_run_id == run_id))
        await engine.dispose()
