import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete

from app.api import admin, auth, portal
from app.db.models import Case, TransferGraph, User
from app.db.session import Session, engine

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires migrated PostgreSQL")


async def test_bank_isolation_notices_and_suspension():
    app = FastAPI()
    for router in (auth.router, admin.router, portal.router):
        app.include_router(router)
    from app.db.models import Run

    prefix = str(uuid.uuid4())
    ids = []
    async with Session.begin() as db:
        for role, bank, status in [
            ("ADMIN", None, "APPROVED"),
            ("OFFICER", "BCB", "APPROVED"),
            ("OFFICER", "NEON", "PENDING"),
        ]:
            user = User(
                email=f"{prefix}-{bank or 'admin'}@test.invalid",
                password_hash=auth.passwords.hash("test-password-long"),
                role=role,
                bank=bank,
                status=status,
            )
            db.add(user)
            await db.flush()
            ids.append(user.id)
        run = Run(
            source_env="pytest",
            city_run_id=prefix,
            starts_at=datetime.now(UTC),
            status="ENDED",
            last_event_n=0,
        )
        db.add(run)
        await db.flush()
        case = Case(
            run_uuid=run.id,
            message_id=prefix,
            bank="BCB",
            context={
                "accounts": {
                    "NB-secret": {
                        "bank": "NEON",
                        "account_id": "NB-secret",
                        "owner": "Private Other Owner",
                        "phone": "01712345678",
                    }
                }
            },
        )
        db.add(case)
        await db.flush()
        db.add(
            TransferGraph(
                case_uuid=case.id,
                ref="TX-test",
                from_bank="BCB",
                from_account="BC-visible",
                to_bank="NEON",
                to_account="NB-secret",
                amount=5000,
            )
        )
        case_id, run_id = case.id, run.id

    def token(user_id):
        import time

        import jwt

        from app.config import settings

        return jwt.encode(
            {"sub": user_id, "iat": int(time.time()), "exp": int(time.time()) + 300},
            settings().jwt_secret.get_secret_value(),
            algorithm="HS256",
        )

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            client.headers["Authorization"] = f"Bearer {token(ids[1])}"
            assert (await client.get("/api/admin/banks")).status_code == 403
            result = await client.get(f"/api/portal/cases/{case_id}")
            assert result.status_code == 200
            assert (
                "NB-secret" not in result.text
                and "Private Other Owner" not in result.text
                and "01712345678" not in result.text
            )
            assert result.json()["hops"][0]["from_account"] == "BC-visible"
            notice = (await client.post("/api/portal/notices", json={"text": "Test bank notice"})).json()
            await client.put(f"/api/portal/notices/{notice['id']}", json={"text": "Updated notice"})
            assert any(
                n["text"] == "Updated notice" for n in (await client.get("/api/portal/notices")).json()
            )
            await client.delete(f"/api/portal/notices/{notice['id']}")
            client.headers["Authorization"] = f"Bearer {token(ids[2])}"
            assert (await client.get("/api/portal/cases")).status_code == 403
            client.headers["Authorization"] = f"Bearer {token(ids[0])}"
            assert (
                await client.patch(f"/api/admin/banks/{ids[1]}", json={"status": "SUSPENDED"})
            ).status_code == 200
            client.headers["Authorization"] = f"Bearer {token(ids[1])}"
            assert (await client.get("/api/portal/cases")).status_code == 403
    finally:
        async with Session.begin() as db:
            await db.execute(delete(TransferGraph).where(TransferGraph.case_uuid == case_id))
            await db.execute(delete(Case).where(Case.id == case_id))
            await db.execute(delete(Run).where(Run.id == run_id))
            await db.execute(delete(User).where(User.id.in_(ids)))
        await engine.dispose()
