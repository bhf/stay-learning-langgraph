"""Every decision the graph makes about where to go next.

Kept apart from the nodes on purpose. A node does work; a router only reads state and
names an edge, and separating them means the whole control flow of the pipeline can be
read in one file rather than inferred from the returns of twenty-six functions.
"""

from __future__ import annotations

from typing import Literal

from langgraph.types import Send

from stay.config import settings
from stay.graph.state import CourseState


def choose_entry(state: CourseState) -> str:
    """Where a run joins the spine.

    Four CLI commands, one graph. `phase` is the only thing that decides this, and
    after this node nothing reads it except the two gate exits -- so every stage is
    the same code whichever command invoked it.
    """
    return {
        "new": "intake",
        "build": "intake",
        "plan": "require_design",
        "write": "require_gates",
        "repair": "repair_seed",
    }[state.get("phase", "new")]


def brief_complete(state: CourseState) -> Literal["ask", "ready"]:
    """Four facts cannot be inferred without changing what the course is.

    Missing ones suspend and ask rather than being guessed, because an invented
    constraint becomes a real one for every stage after it.
    """
    return "ask" if state.get("missing") else "ready"


def gate_verdict(state: CourseState) -> Literal["blocked", "ok"]:
    """A guard's answer. `blocked` is a clean exit, not an error."""
    return "blocked" if state.get("blocked") else "ok"


def after_design_gate(state: CourseState) -> Literal["declined", "continue", "stop"]:
    """Where a run goes once the design gate has been answered.

    `stop` for `course new`, which has done what it was asked; `continue` for
    `course build`, which is the same graph with nobody watching. The gate was
    answered and recorded either way -- that is what makes `--yes` a decision rather
    than a bypass.
    """
    if not state.get("gate_decision", {}).get("approved"):
        return "declined"
    return "continue" if state.get("phase") == "build" else "stop"


def after_plan_gate(state: CourseState) -> Literal["declined", "continue", "stop"]:
    if not state.get("gate_decision", {}).get("approved"):
        return "declined"
    return "continue" if state.get("phase") == "build" else "stop"


def more_modules(state: CourseState) -> Literal["more", "done"]:
    """The `until` of the planning loop, evaluated after every module.

    The total is read from disk rather than carried, for the same reason as everything
    else: a curriculum edited between two runs should change what the loop does.
    """
    from stay.store import load_course

    course = load_course(state["slug"])
    total = len(course.curriculum.modules) if course and course.curriculum else 0
    return "more" if state.get("module_cursor", 0) < total else "done"


def fan_out_wave(state: CourseState) -> list[Send] | str:
    """The wave, dispatched in one superstep.

    Each job is a `Send` payload rather than something the lesson node fetches for
    itself. A lesson that loaded the course would be reading the tree while other
    lessons write into it -- the exact overlap the wave is arranged to avoid -- and it
    would do so once per lesson to get the same answer every time.

    The capstone goes out *beside* the lessons, not after them. It reads the
    curriculum, the assessment and the plans, all settled before the wave starts, and
    never the prose or the merged glossary. That is why it marks in the vocabulary of
    `terminology_introduced` rather than of `glossary.yaml`, which does not exist yet
    while it works.
    """
    jobs = state.get("lesson_jobs") or []
    if not jobs:
        # Nothing to write, but the barrier still runs: `gather` is what clears the
        # channels and lands the manifest, and skipping it would leave the run half
        # finished rather than finished with nothing to do.
        return "gather"
    return [Send("write_lesson", job) for job in jobs] + [
        Send("write_capstone", {"slug": state["slug"]})
    ]


def after_validate(state: CourseState) -> Literal["repair", "stop"]:
    return "repair" if state.get("defects", 0) else "stop"


def repair_again(state: CourseState) -> Literal["again", "done"]:
    """Three stopping conditions and a cap, ported from `repair.ts`.

    The middle one matters most. A model asked twice for the same correction usually
    returns the same text, so without `progressing` the loop would spend its whole
    budget confirming a stalemate. Whatever survives is reported, which is the outcome
    a person can act on.
    """
    if state.get("remaining", 0) == 0:
        return "done"
    if state.get("actionable", 0) == 0:
        return "done"
    if not state.get("progressing", False):
        return "done"
    if state.get("round", 0) >= settings.load().repair_rounds:
        return "done"
    return "again"


def is_transient_model_error(error: BaseException) -> bool:
    """What is worth another attempt unchanged.

    A transport failure is; a schema violation is not, and re-running the same prompt
    mostly reproduces it. That retry lives in `agents/structured.py`, where the error
    text can be shown to the model. LangGraph's default `retry_on` already excludes
    `ValueError` for the same reason -- this only widens it to the connection errors
    the provider SDKs raise.
    """
    import httpx

    if isinstance(error, httpx.TimeoutException | httpx.NetworkError | ConnectionError):
        return True
    status = getattr(getattr(error, "response", None), "status_code", None)
    if status is not None:
        return status == 429 or 500 <= status < 600
    # Rate limits and overloads surface as provider-specific classes with unhelpfully
    # generic base classes, so fall back to the name.
    return type(error).__name__ in {
        "APIConnectionError",
        "APITimeoutError",
        "InternalServerError",
        "OverloadedError",
        "RateLimitError",
    }
