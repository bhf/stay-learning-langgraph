"""The two points where the pipeline stops and asks a person.

Why this file exists in the shape it does: **`interrupt()` replays its whole node**,
top to bottom, when the run resumes. Everything a gate does other than ask therefore
has to live in a different node -- the summary above it, the recording below it.

v2 could put all three in one step because a Mastra suspend returns rather than
replays. Ported naively, that means a full re-load and re-validation of the course on
every resume, and `record_gate` sitting below the interrupt runs twice. That difference
is the whole shape of this file.

Where the gates sit is not arbitrary either. Everything before gate 1 is four model
calls; everything after it is one per module and then three per lesson. Gate 2 sits in
front of the writing for the same reason -- a section in the wrong place costs one plan
to fix before it and a whole lesson to fix after.

A gate is not there to check the rules. Those are checked mechanically, and the gate
shows you the count. It is there for the one question a validator cannot answer:
whether this is the course you wanted.
"""

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from stay.graph.state import CourseState
from stay.store import GATE_ORDER, first_unmet, read_manifest, record_gate
from stay.store.persist import log, today
from stay.validate import validate_course


def _summarise(slug: str, gate: str) -> dict:
    """Everything expensive about a gate, done once.

    Loading the course reads every file in the tree and validating it runs every
    deterministic rule in the method. Both belong above the interrupt, so a person who
    takes a day to answer does not pay for them twice.
    """
    from stay.store import course_dir, load_course

    course = load_course(slug)
    report = validate_course(course_dir(slug))
    defects = [
        {"code": d.code, "message": d.message, "owner": str(d.owner)}
        for d in report.failures()
    ]

    if gate == "design":
        modules = course.curriculum.modules if course and course.curriculum else []
        lessons = [le for m in modules for le in m.lessons]
        minutes = sum(m.estimated_minutes for m in modules)
        headline = (
            f"{len(modules)} modules, {len(lessons)} lessons, {minutes} minutes. "
            "Lesson planning starts after this and is where the cost is."
        )
    else:
        plans = [le for le in (course.lessons if course else []) if le.plan]
        serial = [le.id for le in plans if le.plan and not le.plan.lesson.continuity]
        headline = (
            f"{len(plans)} lesson plans, "
            f"{sum(len(le.plan.sections) for le in plans if le.plan)} sections. "
            + (
                f"{len(serial)} without continuity, so written serially: {', '.join(serial)}. "
                if serial
                else ""
            )
            + "The wave is the expensive half of the course."
        )

    return {
        "gate": gate,
        "slug": slug,
        "summary": headline,
        "defects": defects,
    }


def _ask(state: CourseState, gate: str) -> CourseState:
    """The interrupt, alone in its node.

    Nothing above the call, so a replay costs one dictionary lookup. Nothing below it
    either: writing the decision down is the next node's job, because code below an
    interrupt runs twice and a ledger write is not idempotent in any way a reader
    would enjoy.
    """
    from stay.store import check_gate

    # Already answered, about these exact bytes. Asking again would be asking a person
    # to re-approve a decision nothing has invalidated, which is how a gate stops being
    # read and starts being clicked through. `check_gate` is what makes this safe: it
    # returns False the moment a covered file moves, so a stale approval still asks.
    if check_gate(state["slug"], read_manifest(state["slug"]), gate).met:  # type: ignore[arg-type]
        return {"gate_decision": {"approved": True, "comment": None, "reaffirmed": True}}

    if state.get("auto_approve"):
        # An unattended run still *answers* the gate rather than skipping it, and the
        # answer is signed against the same hashes a person's would be. `--yes` is a
        # decision, not a bypass.
        return {"gate_decision": {"approved": True, "comment": "auto-approved (--yes)"}}
    return {"gate_decision": interrupt(state["gate_summary"])}


def _record(state: CourseState, gate: str) -> CourseState:
    """Written down, not merely remembered.

    The checkpointer would in fact remember it, which is the temptation. It is still
    written to `.state/gates.json` for three reasons a checkpoint cannot cover: the
    ledger records the *hash of every file the gate covered*, so a hand edit afterwards
    retires the approval rather than inheriting it; the ledger is in git beside the
    course, readable without this pipeline installed; and deleting `.runs/` is a cache
    eviction, not a withdrawal of consent.
    """
    slug = state["slug"]
    decision = state.get("gate_decision") or {}
    approved = bool(decision.get("approved"))
    comment = decision.get("comment")

    if decision.get("reaffirmed"):
        # Nothing was decided, so nothing is recorded. Restamping `at` would make an
        # approval look fresher than the moment a person actually gave it.
        return {"defects": len(state.get("gate_summary", {}).get("defects", []))}

    record_gate(
        slug, read_manifest(slug), gate, approved=approved, when=today(), comment=comment
    )
    verdict = "approved" if approved else "declined"
    log(slug, f"{gate}-gate", f"{verdict}{f': {comment}' if comment else ''}")

    return {"defects": len(state.get("gate_summary", {}).get("defects", []))}


# --- gate 1: after assessment, before any lesson is planned ---------------------


async def design_gate_summary(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    return {"gate_summary": _summarise(state["slug"], "design")}


async def design_gate_ask(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    return _ask(state, "design")


async def design_gate_record(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    return _record(state, "design")


# --- gate 2: after every plan, before the wave ----------------------------------


async def plan_gate_summary(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    return {"gate_summary": _summarise(state["slug"], "plan")}


async def plan_gate_ask(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    return _ask(state, "plan")


async def plan_gate_record(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    return _record(state, "plan")


# --- the guards, for runs that enter past a gate --------------------------------


def _guard(slug: str, gates: tuple[str, ...]) -> CourseState:
    """Refuse cleanly if an approval is missing, declined, or out of date.

    `course plan` and `course write` enter the graph past the gate nodes, running
    against a course whose gates were answered on a previous invocation. These are what
    enforce approval on those entries, and they read the *ledger* rather than the run --
    so an approval that was given and then invalidated by a hand edit does not carry.
    """
    blocked = first_unmet(slug, read_manifest(slug), gates)  # type: ignore[arg-type]
    return {"blocked": blocked} if blocked else {"blocked": None}


async def require_design(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    return _guard(state["slug"], ("design",))


async def require_gates(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    return _guard(state["slug"], GATE_ORDER)


async def declined(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """A refusal is a clean exit.

    A person saying no is not a crash, and a guard reporting an unmet gate is telling
    you something true. Both land here, and the CLI turns it into exit code 1.
    """
    reason = state.get("blocked") or "the gate was declined"
    return {"verdict": reason}
