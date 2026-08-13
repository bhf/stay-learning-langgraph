"""Running the graph, and the four config keys that matter.

Why a module rather than a call site: three of the four settings below are silently
wrong by default rather than loudly wrong, so every invocation has to get them right
and there should therefore be only one invocation.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from typing import Any

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph.state import CompiledStateGraph

from stay.config import settings
from stay.graph.build import build_graph
from stay.graph.state import CourseState


@contextlib.asynccontextmanager
async def checkpointer() -> AsyncIterator[AsyncSqliteSaver]:
    """The run store, held open for the length of an invocation.

    `AsyncSqliteSaver`, not `SqliteSaver`: the nodes are async, and mixing a sync saver
    into an async graph either raises or blocks the loop for the length of every write.

    Opened around the whole invoke rather than per node -- a saver per node is a
    connection per superstep, and SQLite has opinions about that.
    """
    config = settings.load()
    config.runs_db.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(config.runs_db)) as saver:
        yield saver


@contextlib.asynccontextmanager
async def compiled() -> AsyncIterator[CompiledStateGraph]:
    async with checkpointer() as saver:
        yield build_graph().compile(checkpointer=saver)


def run_config(slug: str, *, callbacks: list | None = None) -> dict[str, Any]:
    """The config every invocation uses. Four keys, three of them easy to get wrong.

    - **`thread_id` is the slug.** A thread is a course. That is what retires v2's run
      id, which a person had to copy between three commands.
    - **`max_concurrency` is top-level.** Inside `configurable` it is silently ignored:
      the wave runs unbounded, the endpoint rate-limits, and nothing says why. It caps
      *lessons*; the per-endpoint ceiling is a separate semaphore in `config/models.py`,
      because each lesson makes three calls at once.
    - **`recursion_limit` defaults to 25.** The module self-loop and the repair loop are
      supersteps, so a six-module course with two repair rounds exceeds it and dies with
      `GraphRecursionError` after the wave has already been paid for.
    - **`callbacks`** is how tracing attaches. An empty list is valid, which is what lets
      the graph code contain no `if tracing:` branch anywhere.
    """
    current = settings.load()
    return {
        "configurable": {"thread_id": slug},
        "max_concurrency": current.wave_concurrency,
        "recursion_limit": current.recursion_limit,
        "callbacks": callbacks or [],
    }


async def invoke(
    graph: CompiledStateGraph, payload: Any, slug: str, *, callbacks: list | None = None
) -> CourseState:
    """One invocation, committed as it goes.

    `durability="sync"` because a superstep here is a lesson or a module plan -- minutes
    of wall clock and real money. Committing before the next one starts costs one SQLite
    write and means a crash never discards work that was paid for. "async" and "exit"
    trade that for throughput this pipeline does not need.
    """
    return await graph.ainvoke(
        payload, config=run_config(slug, callbacks=callbacks), durability="sync"
    )
