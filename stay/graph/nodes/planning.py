"""One module per superstep, with an edge back to itself.

Why a self-loop rather than a `for` loop inside one node: it costs one extra checkpoint
per module and buys three things a closure cannot have. A crash in module four keeps
modules one to three. Each module gets its own retry budget and its own trace span. And
the loop is visible in the compiled graph rather than hidden inside a function, which
means `course graph` shows it and a topology test can assert it.

v2 had to use a closure -- Mastra's `foreach` has no serial-with-accumulator form, and
`plan-modules.ts` says as much. LangGraph does not have that constraint, so the shape
follows the intent.

**Nothing about earlier modules is carried in state.** `already_introduced` is derived
by reading the plans of every module before the cursor, which is the same rule as
everywhere else: disk is the present tense. It also means a module replanned by hand
changes what the next module is told, for free.
"""

from langchain_core.runnables import RunnableConfig

from stay.agents.planning import plan_one_module
from stay.graph.state import CourseState
from stay.store import load_course
from stay.store.persist import commit, log, persist


def _plans_before(course, cursor: int) -> tuple[list[str], list[dict]]:
    """What the modules before this one have already spent, and what they taught.

    Terms first, because the cap is what makes this stage serial. Then a compact
    summary of each earlier lesson, which is what `references_previous` and
    `assumed_familiar` are chosen from -- the planner is reading the earlier plans, and
    the writer will not be.
    """
    introduced: list[str] = []
    earlier: list[dict] = []
    for module in course.manifest.modules[:cursor]:
        for entry in module.lessons:
            lesson = course.lesson(entry.id)
            if lesson is None or lesson.plan is None:
                continue
            introduced += lesson.plan.lesson.terminology_introduced
            earlier.append(
                {
                    "id": lesson.plan.lesson.id,
                    "title": lesson.plan.lesson.title,
                    "terminology_introduced": lesson.plan.lesson.terminology_introduced,
                    "example_domain": (
                        lesson.plan.lesson.continuity.example_domain
                        if lesson.plan.lesson.continuity
                        else None
                    ),
                }
            )
    return introduced, earlier


async def plan_module(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """Plan the module at `module_cursor`, then hand back to the router.

    A module is planned **whole**. Some plans present and some missing means the module
    is replanned entirely: keeping the survivors would ask the planner to allocate
    terminology around decisions it cannot revise, which is the situation this stage
    exists to avoid. Ported from `plan-modules.ts`.
    """
    slug = state["slug"]
    cursor = state.get("module_cursor", 0)

    course = load_course(slug)
    assert course is not None and course.curriculum is not None

    modules = course.curriculum.modules
    if cursor >= len(modules):
        return {"module_cursor": cursor}

    module = modules[cursor]
    entry = course.manifest.modules[cursor]
    lesson_ids = [le.id for le in entry.lessons]

    # Every plan already on disk: nothing to decide, and re-planning would discard a
    # decision a person may have approved at the gate.
    if all((course.lesson(lid) and course.lesson(lid).plan) for lid in lesson_ids):
        return {
            "module_cursor": cursor + 1,
            "modules_skipped": state.get("modules_skipped", 0) + 1,
        }

    introduced, earlier = _plans_before(course, cursor)
    outcomes = [
        le.model_dump(exclude_none=True)
        for le in (course.outcomes.lessons if course.outcomes else [])
        if le.id in lesson_ids
    ]
    formative = [
        item.model_dump(exclude_none=True)
        for item in (course.assessment.formative if course.assessment else [])
        if item.assesses[:7] in lesson_ids
    ]

    plans = await plan_one_module(
        module=module.model_dump(exclude_none=True),
        lessons=[
            {"id": le.id, "title": le.title, "estimated_minutes": le.estimated_minutes}
            for le in module.lessons
        ],
        outcomes=outcomes,
        formative=formative,
        profile=(
            course.audience.learner_profile.model_dump(exclude_none=True)
            if course.audience
            else {}
        ),
        already_introduced=introduced,
        earlier_lessons=earlier,
        is_final_module=cursor == len(modules) - 1,
        config=config,
    )

    by_id = {le.id: le for le in entry.lessons}
    written: list[str] = []
    for plan in plans.lessons:
        manifest_lesson = by_id.get(plan.lesson.id)
        if manifest_lesson is None:
            # A plan for a lesson the curriculum does not have. Skipped rather than
            # written: the path would have to be invented, and an artefact at a path
            # the manifest does not name is invisible to everything downstream.
            continue
        written.append(persist(slug, manifest_lesson.plan.path, plan))

    commit(slug, written)
    log(
        slug,
        "module-planner",
        f"{module.id}: {len(written)} lessons, "
        f"{sum(len(p.sections) for p in plans.lessons)} sections, "
        f"{sum(len(p.lesson.terminology_introduced) for p in plans.lessons)} new terms",
    )

    return {
        "module_cursor": cursor + 1,
        "modules_planned": state.get("modules_planned", 0) + 1,
        "notes": [f"{module.id}: {plans.notes}"] if plans.notes else [],
    }
