import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy import func, select, text

from app.agent.graph import build_graph
from app.api import admin, auth, debug, portal, replay
from app.city_client.client import city
from app.city_client.sync_docs import DATA, store
from app.config import settings
from app.db.models import Document
from app.db.session import Session, engine
from app.events.dispatcher import run_worker
from app.events.recovery import recover
from app.events.webhook import router as webhook
from app.logging_config import configure_logging
from app.workers.freeze_watcher import watch


@asynccontextmanager
async def lifespan(app):
    configure_logging()
    if len(settings().jwt_secret.get_secret_value()) < 32:
        raise RuntimeError("JWT_SECRET must have at least 32 characters")
    async with Session() as db:
        count = await db.scalar(select(func.count()).select_from(Document).where(Document.scope == "BASE"))
    if not count and (DATA / "documents.json").exists():
        await store(json.loads((DATA / "documents.json").read_text(encoding="utf-8-sig"))["documents"])
    await auth.seed()
    async with AsyncPostgresSaver.from_conn_string(settings().checkpoint_url) as saver:
        await saver.setup()
        app.state.checkpointer = saver
        graph = build_graph(saver)
        stop = asyncio.Event()
        await recover()
        tasks = [asyncio.create_task(run_worker(graph, stop)), asyncio.create_task(watch(graph, stop))]
        app.state.tasks = tasks
        yield
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    await city.close()
    await engine.dispose()


app = FastAPI(title="Golden Hour", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings().cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
for router in (webhook, auth.router, admin.router, portal.router, replay.router, debug.router):
    app.include_router(router)


@app.get("/health")
async def health():
    return {"status": "alive"}


@app.get("/ready")
async def ready():
    async with Session() as db:
        await db.execute(text("SELECT 1"))
        count = await db.scalar(select(func.count()).select_from(Document).where(Document.scope == "BASE"))
    if not getattr(app.state, "checkpointer", None) or count < 97 or any(t.done() for t in app.state.tasks):
        raise HTTPException(503, "Checkpointer, workers or rule store not ready")
    return {"status": "ready", "documents": count}
