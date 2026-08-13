"""Intake through assessment: everything before the first gate.

Four model calls, and the cheapest half of the course. Everything after the gate is
one call per module and then three per lesson, which is why the gate is placed exactly
here -- it is the last cheap moment to change what the course is.

Every node is **idempotent by artefact**: if the file it would write already exists, it
returns without calling a model. That is what makes a re-run after a crash resume
rather than restart, and it is why `course new` on a finished course costs nothing.
"""

# No `from __future__ import annotations`: LangGraph reads the resolved annotation of
# `config` to decide whether to pass it, and a string it cannot match means the node
# silently never receives one -- orphaning every trace underneath it.

from langchain_core.runnables import RunnableConfig

from stay.agents import design
from stay.graph.state import CourseState
from stay.schemas import Audience, Curriculum, Outcomes
from stay.store import artefact_path, exists, load_course, read_artefact
from stay.store.persist import commit, log, persist

REQUIRED_BRIEF_FIELDS = ("topic", "audience", "experience", "time_available")


async def intake(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """Work out what is still missing from the brief.

    Recomputed rather than assumed after an answer lands, because a person may reply to
    two of three questions and the third still has to be asked.
    """
    brief = dict(state.get("brief") or {})
    missing = [f for f in REQUIRED_BRIEF_FIELDS if not brief.get(f)]
    return {"brief": brief, "missing": missing}


async def ask_brief(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """The interrupt, alone in its node.

    Four facts cannot be inferred without changing what the course is. Asking costs a
    round trip; guessing costs a course aimed at the wrong person, discovered after the
    wave has been paid for.
    """
    from langgraph.types import interrupt

    missing = state.get("missing") or []
    answer = interrupt(
        {
            "kind": "brief",
            "missing": missing,
            "question": (
                "These cannot be inferred without changing what the course is: "
                f"{', '.join(missing)}. Invented answers become real constraints for "
                "every later stage."
            ),
        }
    )
    return {"brief": {**(state.get("brief") or {}), **(answer or {})}}


async def moderate(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """Screen the brief before anything touches disk.

    v1 had no input moderation and did not need one: a person was watching every turn.
    This pipeline runs unattended, so the check goes here -- before `scaffold`, which is
    the first side-effecting step -- and looks at the whole brief as one message, since
    a topic and an audience that are each unremarkable can be a different thing together.

    Skipped once the course exists, and that is not a hole. The screen guards the first
    write; if the directory is already there the brief was screened when it was made,
    and re-screening it cannot un-write anything. Without this, every re-run of
    `course new` spends a model call to reach the same conclusion about the same words.
    """
    from stay.guardrails.moderation import screen_brief
    from stay.store import MANIFEST_PATH

    if exists(state["slug"], MANIFEST_PATH):
        return {}

    await screen_brief(state.get("brief") or {}, config=config)
    return {}


async def scaffold(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """Create the course directory and a manifest listing everything as missing.

    Listing every artefact up front, all `missing`, is what lets the rest of the
    pipeline ask the manifest what exists rather than asking the filesystem.
    """
    from stay.store import MANIFEST_PATH, blank_manifest, write_manifest
    from stay.store.persist import today

    slug = state["slug"]
    if exists(slug, MANIFEST_PATH):
        return {}

    brief = state.get("brief") or {}
    manifest = blank_manifest(
        slug,
        title=brief.get("title") or brief["topic"],
        language=brief.get("language", "en"),
        today=today(),
    )
    write_manifest(slug, manifest)
    log(slug, "scaffold", f"created {slug}")
    return {}


async def audience(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    slug = state["slug"]
    path = artefact_path("audience")
    if exists(slug, path):
        return {}

    result = await design.write_audience(state.get("brief") or {}, config=config)
    commit(slug, [persist(slug, path, Audience(learner_profile=result.learner_profile))])
    log(
        slug,
        "audience-analyst",
        f"{len(result.learner_profile.common_misconceptions)} misconceptions, "
        f"{len(result.learner_profile.prerequisites.must_teach)} to teach",
    )
    return {"notes": [f"audience: {result.notes}"] if result.notes else []}


async def curriculum(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """Write the sequence, the manifest skeleton, and the misconception assignments.

    Three writes rather than one, and the second two are the reason this stage is not
    interchangeable with the others. The skeleton is what turns a curriculum into paths
    on disk; the `address_in` backfill is the pipeline's single permitted cross-stage
    edit, and it deliberately does not cascade staleness because it records a decision
    about `audience.yaml` rather than a change to what it says.
    """
    slug = state["slug"]
    path = artefact_path("curriculum")
    if exists(slug, path):
        return {}

    course = load_course(slug)
    assert course is not None, "scaffold runs first"
    profile = read_artefact(slug, artefact_path("audience"), Audience)

    result = await design.write_curriculum(profile, config=config)
    written = [persist(slug, path, Curriculum(modules=result.modules))]

    # The skeleton, built with the existing manifest in hand so a re-plan keeps the
    # slugs it already has rather than renaming every file in the course.
    from stay.store import read_manifest, skeleton_from_curriculum, write_manifest

    manifest = read_manifest(slug)
    manifest.modules = skeleton_from_curriculum(Curriculum(modules=result.modules), manifest)
    write_manifest(slug, manifest)

    # The backfill. Matched on the misconception text the analyst wrote, because that is
    # the only handle the two artefacts share -- a misconception has no id.
    assigned = {m.misconception: m.address_in for m in result.misconception_lessons}
    if assigned:
        for entry in profile.learner_profile.common_misconceptions:
            if entry.misconception in assigned:
                entry.address_in = assigned[entry.misconception]
        written.append(persist(slug, artefact_path("audience"), profile))

    commit(slug, written)
    log(
        slug,
        "curriculum-designer",
        f"{len(result.modules)} modules, "
        f"{sum(len(m.lessons) for m in result.modules)} lessons, "
        f"{sum(m.estimated_minutes for m in result.modules)} minutes",
    )
    return {"notes": [f"curriculum: {result.notes}"] if result.notes else []}


async def outcomes(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    slug = state["slug"]
    path = artefact_path("outcomes")
    if exists(slug, path):
        return {}

    profile = read_artefact(slug, artefact_path("audience"), Audience)
    sequence = read_artefact(slug, artefact_path("curriculum"), Curriculum)

    result = await design.write_outcomes(profile, sequence, config=config)
    commit(slug, [persist(slug, path, Outcomes(lessons=result.lessons))])
    log(
        slug,
        "outcomes-designer",
        f"{sum(len(le.outcomes) for le in result.lessons)} outcomes "
        f"across {len(result.lessons)} lessons",
    )
    return {"notes": [f"outcomes: {result.notes}"] if result.notes else []}


async def assessment(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    slug = state["slug"]
    path = artefact_path("assessment")
    if exists(slug, path):
        return {}

    profile = read_artefact(slug, artefact_path("audience"), Audience)
    sequence = read_artefact(slug, artefact_path("curriculum"), Curriculum)
    targets = read_artefact(slug, artefact_path("outcomes"), Outcomes)

    result = await design.write_assessment(profile, sequence, targets, config=config)
    from stay.schemas import Assessment

    commit(
        slug,
        [
            persist(
                slug,
                path,
                Assessment(
                    diagnostic=result.diagnostic,
                    formative=result.formative,
                    checkpoints=result.checkpoints,
                    summative=result.summative,
                ),
            )
        ],
    )
    log(
        slug,
        "assessment-designer",
        f"{len(result.formative)} formative, {len(result.checkpoints)} checkpoints, "
        f"{len(result.diagnostic.items)} diagnostic",
    )
    return {"notes": [f"assessment: {result.notes}"] if result.notes else []}
