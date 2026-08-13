"""Handing defects back to the stage that produced them, a bounded number of times.

v1 reported defects and stopped there. That is a defensible position -- a person reads
the list and decides -- but it means an unattended run finishes with a course nobody
has looked at and a list nobody has read.

Two constraints make the loop safe rather than merely automatic:

**Only leaf artefacts are repaired.** A defect in the audience, the curriculum, the
outcomes, the assessment or a lesson plan is reported and never auto-fixed, because
those were approved at a gate and everything downstream was written against what they
said. Silently editing one turns an approval into a signature on a document that has
since changed. `REPAIRABLE` is the list, and the router never sends anything else.

**It stops on a round that fixed nothing.** A model asked twice for the same correction
usually returns the same text, so without that check the loop would spend its whole
budget confirming a stalemate. That matters more than the round cap, which is only
there for the case where each round genuinely helps a little and the budget runs out.

What survives is reported, which is the outcome a person can act on.
"""

import asyncio
import re

from langchain_core.runnables import RunnableConfig

from stay.agents import wave as agents
from stay.graph.state import CourseState
from stay.prompts import repair_instruction
from stay.schemas import Exercises, GlossaryFragment, Project, Quiz
from stay.store import artefact_path, course_dir, load_course, write_text
from stay.store.persist import commit, log, persist
from stay.validate import REPAIRABLE, Defect, Owner, validate_course


def _actionable(defects: list[Defect]) -> list[Defect]:
    return [d for d in defects if d.owner in REPAIRABLE]


#: The term a retrieval defect is about: "'cache expiry' is asked for in an exercise
#: or a quiz". Quoted because a term can be two words.
_QUOTED_TERM = re.compile(r"'([^']+)'")


def _route(course, defects: list[Defect]) -> dict[tuple[str, Owner], list[Defect]]:
    """Group defects by the artefact that has to change.

    Keyed by (lesson id or "", owner) rather than by path, because the owner is what
    names the prompt to re-run. v2 declared an `owner` field and then routed on path
    string matching, which meant the field was decorative and a defect whose message
    happened not to contain a path went nowhere.

    Most defects name their lesson in the message. Retrieval defects do not -- they
    name a *term* -- so the glossary's `first_used` is used to find the lesson that
    introduced it. That makes them repairable, which neither predecessor managed: v1
    reported them and stopped, and v2's routing had no way to turn a term into a file.
    """
    by_lesson = {le.id: le for le in course.lessons}
    introduced_in = {
        term.term: term.first_used for term in (course.glossary.terms if course.glossary else [])
    }
    grouped: dict[tuple[str, Owner], list[Defect]] = {}

    for defect in defects:
        owner = defect.owner
        if owner not in REPAIRABLE:
            continue

        lesson_id = ""
        for candidate in by_lesson:
            if candidate in defect.message:
                lesson_id = candidate
                break

        if not lesson_id and defect.code == "ret":
            # A term nothing asks for. Hand it to the quiz of the lesson that
            # introduced it -- that quiz's own instructions already say every term the
            # lesson introduces has to become one the learner produces, so this is
            # asking the stage to finish a job it was already given.
            match = _QUOTED_TERM.search(defect.message)
            if match:
                lesson_id = introduced_in.get(match.group(1), "")

        if owner is not Owner.PROJECT and not lesson_id:
            # A repairable defect naming no lesson cannot be handed to a lesson stage.
            continue
        grouped.setdefault((lesson_id, owner), []).append(defect)
    return grouped


def _as_instruction(defect: Defect) -> str:
    """The defect, phrased as the thing to do about it.

    Most messages already read that way. Retrieval messages do not: `'cache expiry' is
    asked for in an exercise or a quiz` states the condition that should hold, which as
    an instruction reads backwards -- a model handed it will reasonably conclude the
    term is already covered. Said forwards, it is a one-line brief.
    """
    if defect.code == "ret":
        match = _QUOTED_TERM.search(defect.message)
        if match:
            return (
                f"the term '{match.group(1)}' is defined in this lesson but no quiz item "
                "asks the learner to produce it; add or rework an item so it does"
            )
    return defect.message


async def repair_seed(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """Count what is wrong before the first round, so `progressing` has a baseline."""
    report = validate_course(course_dir(state["slug"]))
    failures = report.failures()
    actionable = _actionable(failures)
    return {
        "round": 0,
        "remaining": len(failures),
        "actionable": len(actionable),
        "progressing": True,
        "rewritten": None,
        "defects": len(failures),
    }


async def repair_round(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """One pass: hand each owner its defects, rewrite, re-validate, recount."""
    slug = state["slug"]
    course = load_course(slug)
    assert course is not None

    report = validate_course(course_dir(slug))
    before = len(report.failures())
    grouped = _route(course, report.failures())

    if not grouped:
        return {
            "round": state.get("round", 0) + 1,
            "remaining": before,
            "actionable": 0,
            "progressing": False,
        }

    jobs = await _rebuild_jobs(slug)

    async def repair_one(key: tuple[str, Owner], defects: list[Defect]) -> list[str]:
        lesson_id, owner = key
        instruction = repair_instruction(
            [(d.code, lesson_id or "", _as_instruction(d)) for d in defects]
        )

        if owner is Owner.PROJECT:
            return await _repair_capstone(slug, course, instruction, config)

        job = jobs.get(lesson_id)
        if job is None:
            return []
        return await _repair_lesson(slug, job, owner, instruction, config)

    results = await asyncio.gather(
        *(repair_one(key, defects) for key, defects in grouped.items())
    )
    rewritten = sorted({path for paths in results for path in paths})
    if rewritten:
        commit(slug, rewritten)

    after = validate_course(course_dir(slug)).failures()
    log(
        slug,
        "repair",
        f"round {state.get('round', 0) + 1}: {before} -> {len(after)} defects, "
        f"{len(rewritten)} files rewritten",
    )

    return {
        "round": state.get("round", 0) + 1,
        "remaining": len(after),
        "actionable": len(_actionable(after)),
        # The condition that matters most. A round that did not reduce the count is a
        # model returning the same text, and another round buys the same answer again.
        "progressing": len(after) < before,
        "rewritten": rewritten,
        "defects": len(after),
    }


async def repair_report(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    """Say what survived, and why the loop stopped.

    The reason matters as much as the count: "nothing left" and "a round fixed nothing"
    are different situations and want different responses from a person.
    """
    from stay.config import settings

    remaining = state.get("remaining", 0)
    if remaining == 0:
        why = "clean"
    elif state.get("actionable", 0) == 0:
        why = "nothing left that a stage can fix -- the rest are upstream of the gates"
    elif not state.get("progressing", True):
        why = "a round fixed nothing, so another would return the same text"
    else:
        why = f"the {settings.load().repair_rounds}-round cap"

    log(slug := state["slug"], "repair", f"stopped: {why}, {remaining} defects remain")
    return {
        "defects": remaining,
        "verdict": (
            f"{remaining} defect{'' if remaining == 1 else 's'} remain in {slug} ({why})"
            if remaining
            else f"{slug} is clean"
        ),
    }


# --- the parts that actually rewrite -------------------------------------------


async def _rebuild_jobs(slug: str) -> dict[str, dict]:
    """The same jobs the wave built, keyed by lesson.

    Rebuilt rather than carried: the repair loop runs after `gather` cleared them, and
    re-deriving from disk means a repair sees the prose that is actually there.
    """
    from stay.graph.nodes.wave import collect_lessons

    state = await collect_lessons({"slug": slug})
    return {job["lesson"]["id"]: job for job in state.get("lesson_jobs") or []}


async def _repair_lesson(
    slug: str, job: dict, owner: Owner, instruction: str, config: RunnableConfig | None
) -> list[str]:
    lesson_id = job["lesson"]["id"]
    paths = job["paths"]
    repaired = {**job, "repair": instruction}

    if owner is Owner.CONTENT:
        result = await agents.write_prose(repaired, config=config)
        return [
            write_text(slug, paths["content"], result.markdown.rstrip("\n") + "\n"),
            persist(
                slug, paths["glossary"], GlossaryFragment(lesson=lesson_id, terms=result.terms)
            ),
        ]
    if owner is Owner.EXERCISES:
        result = await agents.write_exercises(repaired, config=config)
        return [
            persist(
                slug, paths["exercises"], Exercises(lesson=lesson_id, exercises=result.exercises)
            )
        ]
    if owner is Owner.QUIZ:
        result = await agents.write_quiz(repaired, config=config)
        return [persist(slug, paths["quiz"], Quiz(lesson=lesson_id, items=result.items))]
    return []


async def _repair_capstone(
    slug: str, course, instruction: str, config: RunnableConfig | None
) -> list[str]:
    result = await agents.write_capstone(
        {
            "curriculum": course.curriculum.model_dump(exclude_none=True),
            "assessment": course.assessment.model_dump(exclude_none=True),
            "profile": course.audience.learner_profile.model_dump(exclude_none=True),
            "plans": [le.plan.model_dump(exclude_none=True) for le in course.lessons if le.plan],
            "repair": instruction,
        },
        config=config,
    )
    return [
        persist(
            slug,
            artefact_path("project"),
            Project(project=result.project, milestones=result.milestones, rubric=result.rubric),
        )
    ]
