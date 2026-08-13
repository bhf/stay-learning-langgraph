"""Tracing, wired so the pipeline does not know whether it is on.

The whole module degrades to no-ops when Langfuse is unreachable. A course-authoring
run that fails because the observability stack is down has traded a diagnostic for an
outage, which is a bad trade at any uptime.

`callbacks()` returning `[]` is the trick that makes that stick: `config={"callbacks":
[]}` is valid LangGraph, so **there is no `if tracing:` branch anywhere in the graph
code**. A degradation path with no branches guarding it cannot rot untested, because it
is the same path.

Why trace this pipeline at all: the failures worth catching are not exceptions. A stage
that returns a well-formed artefact from a misread profile costs a whole wave
downstream, and nothing in the artefact says so. The only way to see it is to read what
the stage was actually sent.
"""

from __future__ import annotations

import contextlib
import logging
import os
from collections.abc import Iterator
from functools import cache

log = logging.getLogger(__name__)

__all__ = ["callbacks", "enabled", "flush", "new_trace_id", "run_context", "shutdown"]


@cache
def enabled() -> bool:
    """True only if tracing is switched on, configured, *and* the server answers.

    Four layers, each independently sufficient, and the order matters: the cheapest
    check first, so a fresh clone with no keys never opens a socket.

    Cached, because `auth_check()` costs a round trip and a stack that is down at the
    first node is down at all of them. One timeout per process, not one per node.
    """
    if os.environ.get("LANGFUSE_TRACING_ENABLED", "").strip().lower() in {"0", "false", "no"}:
        return False
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        # The default state of a fresh clone, so a new contributor gets a working
        # pipeline before they get a working Langfuse.
        return False
    try:
        from langfuse import get_client

        return bool(get_client().auth_check())
    except Exception as exc:
        log.info("Langfuse is configured but not reachable (%s); tracing off", exc)
        return False


def new_trace_id(seed: str) -> str | None:
    """A trace id minted before the run, deterministically from the slug.

    So a score computed *after* the graph finishes can still be attached to the trace
    the graph produced. Langfuse joins scores to traces by id and does not require the
    trace to exist first, which is what makes this work.
    """
    if not enabled():
        return None
    from langfuse import Langfuse

    return Langfuse.create_trace_id(seed=seed)


def callbacks(trace_id: str | None = None) -> list:
    """The handler list to hand LangGraph. Empty when tracing is off.

    Empty rather than None, and that is the point -- see the module docstring.
    """
    if not enabled():
        return []
    try:
        from langfuse.langchain import CallbackHandler

        # v4's CallbackHandler takes only `public_key` and `trace_context`. Everything
        # else -- user, session, tags, trace name -- moved to `propagate_attributes`.
        return [
            CallbackHandler(trace_context={"trace_id": trace_id} if trace_id else None)
        ]
    except Exception as exc:
        log.warning("could not build the Langfuse handler (%s); tracing off", exc)
        return []


@contextlib.contextmanager
def run_context(slug: str, phase: str) -> Iterator[None]:
    """Name the trace and group it with every other run of the same course.

    The session is the slug, so a course's whole history -- design, planning, the wave,
    every repair -- is one thread in the UI rather than a dozen unrelated traces. That
    is the view that answers "why does this course look like this".

    Called as early as possible, wrapping the root span: `propagate_attributes` does not
    apply retroactively, and Langfuse's aggregations only match observations that
    actually carry the attribute.
    """
    if not enabled():
        yield
        return
    try:
        from langfuse import propagate_attributes

        with propagate_attributes(
            trace_name=f"course {phase}",
            session_id=slug,
            tags=["stay-learning", phase],
        ):
            yield
    except Exception as exc:
        log.warning("could not set trace attributes (%s); continuing untraced", exc)
        yield


def flush() -> None:
    """Block until queued spans are exported.

    Needed because the CLI is a short-lived process: without it the run ends and the
    exporter is torn down with spans still in the queue.
    """
    if not enabled():
        return
    with contextlib.suppress(Exception):
        from langfuse import get_client

        get_client().flush()


def shutdown() -> None:
    if not enabled():
        return
    with contextlib.suppress(Exception):
        from langfuse import get_client

        get_client().shutdown()


def reset() -> None:
    """Drop the cached verdict. For tests that move the environment underneath."""
    enabled.cache_clear()
