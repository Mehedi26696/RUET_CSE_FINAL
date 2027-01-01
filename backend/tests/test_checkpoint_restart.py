import asyncio
import os
import uuid
from typing import TypedDict

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph

from app.config import settings


@pytest.mark.skipif(not os.getenv("TEST_DATABASE"), reason="Requires PostgreSQL checkpoint store")
def test_checkpoint_survives_new_connection():
    class State(TypedDict):
        value: int

    async def increment(state):
        return {"value": state["value"] + 1}

    async def exercise():
        thread = f"pytest-{uuid.uuid4()}"
        config = {"configurable": {"thread_id": thread}}
        builder = StateGraph(State)
        builder.add_node("first", increment)
        builder.add_node("second", increment)
        builder.add_edge(START, "first")
        builder.add_edge("first", "second")
        builder.add_edge("second", END)
        async with AsyncPostgresSaver.from_conn_string(settings().checkpoint_url) as saver:
            await saver.setup()
            graph = builder.compile(checkpointer=saver, interrupt_after=["first"])
            result = await graph.ainvoke({"value": 0}, config)
            assert result["value"] == 1
        # Entire connection/saver/graph replaced, as during a backend restart.
        async with AsyncPostgresSaver.from_conn_string(settings().checkpoint_url) as saver:
            graph = builder.compile(checkpointer=saver)
            state = await graph.aget_state(config)
            assert state.next == ("second",)
            result = await graph.ainvoke(None, config)
            assert result["value"] == 2
            await saver.adelete_thread(thread)

    asyncio.run(exercise(), loop_factory=asyncio.SelectorEventLoop)
