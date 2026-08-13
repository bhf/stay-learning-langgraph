"""Which model does which job.

**This is the only file in the project that names a provider.** Every stage asks for a
*role* -- the kind of thinking it needs -- and never for a model, so swapping provider
is one edit here and none anywhere else. v1 went further and named no model at all,
which made it genuinely provider-agnostic and also meant nobody could say what a run
had cost or compare two runs; the role indirection keeps most of the first property
without giving up the second.

The roles are separated because the jobs genuinely differ. Deciding what a course
contains and in what order is the expensive reasoning; producing four quiz distractors
from a finished plan is not. Running both on one model means either overpaying for the
second or underpowering the first.

    analysis  reading a brief, profiling a learner, finding misconceptions
    planning  sequencing, levelling, deciding what a lesson contains
    writing   prose, exercises, quiz items, rubric levels
    judging   scorers, which mark work rather than produce it

Two paths reach a model and the difference is one variable. By default a role resolves
to `ChatAnthropic` and needs `ANTHROPIC_API_KEY`. With `STAY_MODEL_URL` set it resolves
to an OpenAI-compatible client pointed there instead, needing no provider key at all --
v2's `tools/claude-proxy` serves exactly that route from a local Claude Code session and
maps a `json_schema` request onto the CLI's own `--json-schema` validation, so the
structured-output guarantee every stage depends on survives the trip. The role still
decides which model is asked for; only who answers changes.
"""

from __future__ import annotations

import asyncio
import os
from functools import cache
from typing import Literal

from langchain_core.language_models import BaseChatModel

Role = Literal["analysis", "planning", "writing", "judging"]
ROLES: tuple[Role, ...] = ("analysis", "planning", "writing", "judging")

#: Sensible defaults, not recommendations. Planning gets the strongest model because
#: every later stage inherits its mistakes; writing gets a cheaper one because it runs
#: once per lesson per artefact and its output is checked mechanically afterwards.
DEFAULTS: dict[Role, str] = {
    "analysis": "claude-sonnet-4-6",
    "planning": "claude-opus-4-7",
    "writing": "claude-sonnet-4-6",
    "judging": "claude-sonnet-4-6",
}

#: A lesson is thousands of words, and the default output cap on a chat model is sized
#: for a chat reply. This is the single most common cause of an artefact that fails
#: schema validation for no visible reason: it was not malformed, it was cut off.
MAX_TOKENS = 16_000


def model_name_for(role: Role) -> str:
    """The model a role asks for, named, whoever ends up answering."""
    return (
        os.environ.get(f"STAY_MODEL_{role.upper()}")
        or os.environ.get("STAY_MODEL")
        or DEFAULTS[role]
    )


def base_url() -> str | None:
    return os.environ.get("STAY_MODEL_URL") or None


@cache
def model_for(role: Role) -> BaseChatModel:
    """Resolved once per role and reused.

    So that two stages asking for the same role are asking for the same object, and a
    trace showing two `analysis` spans is showing two calls to the same thing.
    """
    name = model_name_for(role)
    url = base_url()

    if url is None:
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=name, max_tokens=MAX_TOKENS)  # type: ignore[call-arg]

    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=name,
        base_url=url,
        # An endpoint of your own usually wants no key, but the client insists on
        # sending the header, so send something rather than nothing.
        api_key=os.environ.get("STAY_MODEL_API_KEY", "unused"),  # type: ignore[arg-type]
        max_tokens=MAX_TOKENS,
        # The proxy validates against Claude Code's own --json-schema, which does not
        # require every property to be in `required` the way OpenAI strict mode does.
        # Leaving strict off is what lets an optional field stay optional.
        use_responses_api=False,
    )


_semaphore: asyncio.Semaphore | None = None
_semaphore_size: int | None = None


def concurrency_gate() -> asyncio.Semaphore:
    """A ceiling on model calls in flight, independent of how wide the graph is.

    `max_concurrency` on the graph caps *lessons*, and each lesson makes three calls
    at once -- so a cap of 4 is 12 requests, against a local proxy that defaults to
    serving 2. The graph cap is about the shape of the work; this is about what the
    endpoint will tolerate, and they are not the same number.

    Built lazily because a semaphore binds to the running loop, and the CLI creates
    its loop after import.
    """
    global _semaphore, _semaphore_size
    from stay.config import settings

    size = settings.load().model_concurrency
    if _semaphore is None or _semaphore_size != size:
        _semaphore = asyncio.Semaphore(size)
        _semaphore_size = size
    return _semaphore


def reset() -> None:
    """Drop the cached clients. For tests that move the environment underneath."""
    global _semaphore, _semaphore_size
    model_for.cache_clear()
    _semaphore = None
    _semaphore_size = None


def model_table() -> list[tuple[str, str]]:
    """Every role and the model currently behind it, for `course models`."""
    url = base_url()
    return [
        (role, f"{model_name_for(role)} via {url}" if url else model_name_for(role))
        for role in ROLES
    ]


def credentials_hint() -> str | None:
    """What is missing, if anything, phrased as the thing to do about it.

    Checked rather than discovered at the first model call, because that call is
    usually several minutes into a run.
    """
    if base_url():
        return None
    if os.environ.get("ANTHROPIC_API_KEY"):
        return None
    return (
        "No ANTHROPIC_API_KEY, and STAY_MODEL_URL is unset. Either export a key, or "
        "point STAY_MODEL_URL at an OpenAI-compatible endpoint "
        "(see tools/claude-proxy in the Mastra port, which needs no key)."
    )
