"""What travels between nodes, and what deliberately does not.

Why so little is in here: LangGraph writes the whole state to the checkpointer on
**every superstep**, and a thread in this pipeline is a course -- so it lives as long
as the course does. Anything put in this file is therefore both re-serialised
constantly and *remembered* across a resume days later.

v2's rule was that steps thread only `{slug}` and reload from disk. It survives, and
gains a second argument LangGraph did not have to make:

1. Re-reading is what makes every stage re-enterable. `course write` after a hand edit
   must see the hand edit; a stage carrying the curriculum in memory would write prose
   against a curriculum nobody has any more.
2. Putting a loaded course in state would make staleness **durable**. Resuming a
   three-day-old thread would replay a three-day-old curriculum. Disk is the only
   thing entitled to be the present tense.

The rule is broken in exactly one place, knowingly: `Send` needs a payload, so the
lesson jobs travel. That is argued for at its declaration.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

#: Which CLI command started this run. Read only by the entry router and by the two
#: gate exits -- everything else is phase-blind, which is what makes one graph serve
#: four commands without any node knowing which one it is in.
Phase = Literal["new", "plan", "write", "repair", "build"]


def extend(left: list | None, right: list | None) -> list:
    """Append, with None meaning reset.

    `operator.add` is the documented fan-in reducer and it is enough for one run. It
    is not enough here, because a thread is a course: the second `course write` on the
    same slug would inherit the first one's file list and re-commit files it never
    touched. Returning None for a channel clears it, which is the only way to say
    "empty" through a reducer that otherwise only grows.
    """
    if right is None:
        return []
    return [*(left or []), *right]


class CourseState(TypedDict, total=False):
    """The run, not the course. The course is on disk."""

    # --- identity -------------------------------------------------------------
    slug: str
    phase: Phase
    #: Set by `--yes`. It does not bypass a gate; it *answers* one, and the answer is
    #: recorded to gates.json with the same hashes a person's would be.
    auto_approve: bool

    # --- intake; alive only until scaffold -------------------------------------
    brief: dict[str, Any]
    missing: list[str]

    # --- gates ------------------------------------------------------------------
    #: Computed by one node and read by the next, because the node that calls
    #: `interrupt()` must have nothing expensive above it -- everything above an
    #: interrupt runs again on resume.
    gate_summary: dict[str, Any]
    gate_decision: dict[str, Any]
    #: Set instead of the rest when a guard stopped the run. A refusal is a clean
    #: exit, not a crash: a person saying no is not an error.
    blocked: str | None

    # --- serial module planning --------------------------------------------------
    #: A cursor, not a list of modules. The modules are in curriculum.yaml and the
    #: plans already written are on disk, so the loop needs its position and nothing
    #: else -- and a resumed thread reads today's curriculum rather than replaying the
    #: one it was started with.
    module_cursor: int
    modules_planned: int
    modules_skipped: int

    # --- the wave -----------------------------------------------------------------
    #: The one break in "only the slug travels". `Send` needs a payload, and the
    #: alternative -- each lesson node loading the course itself -- would read the tree
    #: while other lessons are writing into it, which is the exact race the wave is
    #: arranged to avoid. Built once, before any writer starts, and cleared by `gather`
    #: so a copy of every plan does not sit in the checkpoint until the thread is deleted.
    lesson_jobs: list[dict[str, Any]]
    written: Annotated[list[str], extend]
    notes: Annotated[list[str], extend]

    # --- repair ---------------------------------------------------------------------
    #: Counters live in the state rather than in a Python loop variable because the
    #: checkpointer has to be able to answer "which round is this?" after a crash
    #: mid-round.
    round: int
    actionable: int
    remaining: int
    progressing: bool
    rewritten: Annotated[list[str], extend]

    # --- reporting --------------------------------------------------------------------
    defects: int
    verdict: str


class LessonJob(TypedDict):
    """The input schema of `write_lesson`, declared apart from `CourseState`.

    Passed to `add_node(input_schema=...)` so a lesson's context is a *task input* --
    delivered by `Send`, consumed by the superstep, gone -- rather than a channel in
    the main state that every later checkpoint would carry. The node's return value
    still merges into `CourseState` through the reducers above.

    A port of `lessonJob` in `src/mastra/workflows/wave.ts`, and the fields are what
    they are because each answers a question the writer would otherwise have to read
    another lesson's output to answer.
    """

    slug: str
    lesson: dict[str, str]
    paths: dict[str, str]
    plan: dict[str, Any]
    outcomes: list[dict[str, Any]]
    formative: list[dict[str, Any]]
    profile: dict[str, Any]
    #: Misconceptions this lesson is the one assigned to correct.
    corrects: list[dict[str, Any]]
    #: All of them, because a distractor is a live belief and any of them may be one.
    misconceptions: list[dict[str, Any]]
    #: Titles for `references_previous`, so the prose can cite by id *and* title
    #: without opening the lesson it is citing.
    referenced: list[dict[str, str]]
    #: What earlier lessons already named, so this one does not redefine it.
    established: list[dict[str, Any]]


class CapstoneJob(TypedDict):
    slug: str
