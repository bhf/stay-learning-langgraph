"""Every knob, in one place, read from the environment.

Why one module rather than `os.environ` at the point of use: a setting read where it
is used is a setting nobody can enumerate. `course settings` prints this table, which
is the difference between "the wave seems slow" and "the wave is capped at 4".

Names are v2's, so a `.env` from either project works against the other.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from stay.store.paths import courses_root, project_root


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


@dataclass(frozen=True, slots=True)
class Settings:
    #: How many lessons the wave writes at once. The graph's `max_concurrency`.
    wave_concurrency: int
    #: A hard ceiling on model calls in flight, independent of graph width. The graph
    #: cap counts lessons; each lesson makes three concurrent calls, so a cap of 4
    #: lessons is 12 requests. This one is about the endpoint, and the local proxy
    #: defaults to serving 2.
    model_concurrency: int
    #: Rounds the repair loop may spend. Two, because a model asked twice for the same
    #: correction usually returns the same text.
    repair_rounds: int
    #: Supersteps a run may take. The module loop and the repair loop are supersteps,
    #: so a six-module course with two repair rounds passes LangGraph's default of 25
    #: and dies after the wave has already been paid for.
    recursion_limit: int
    #: Where suspended runs live. A cache: deleting it loses resumability, never a
    #: course and never a recorded approval.
    runs_db: Path
    courses_dir: Path
    tracing: bool

    def table(self) -> list[tuple[str, str]]:
        return [
            ("courses", str(self.courses_dir)),
            ("runs db", str(self.runs_db)),
            ("wave concurrency", str(self.wave_concurrency)),
            ("model concurrency", str(self.model_concurrency)),
            ("repair rounds", str(self.repair_rounds)),
            ("recursion limit", str(self.recursion_limit)),
            ("tracing", "on" if self.tracing else "off"),
        ]


def load() -> Settings:
    """Read the environment now.

    Not cached: the tests move `COURSES_DIR` between cases, and a process that read
    its settings once at import could not be told anything afterwards.
    """
    runs_db = os.environ.get("STAY_RUNS_DB")
    return Settings(
        wave_concurrency=_int("STAY_WAVE_CONCURRENCY", 4),
        model_concurrency=_int("STAY_MODEL_CONCURRENCY", 8),
        repair_rounds=_int("STAY_REPAIR_ROUNDS", 2),
        recursion_limit=_int("STAY_RECURSION_LIMIT", 150),
        runs_db=Path(runs_db) if runs_db else project_root() / ".runs" / "graph.db",
        courses_dir=courses_root(),
        tracing=_flag("LANGFUSE_TRACING_ENABLED", True),
    )
