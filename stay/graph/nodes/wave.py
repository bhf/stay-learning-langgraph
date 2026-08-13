"""The expensive half, written all at once.

Once every plan exists, no lesson needs anything from another lesson, so the whole
course is written together. What makes that safe is not optimism about file locking:

**No two nodes in the wave write the same file.** Each lesson writer owns its own `.md`
and its own `.glossary.yaml`; the exercises and quiz nodes own theirs. The shared files
-- `course.yaml`, `glossary.yaml`, `.state/` -- are not written by wave nodes at all.
They are written once, afterwards, by `gather` and the nodes below it. Four agents
appending to one run log lose each other's lines without any of them failing, and a
lost line is worse than a wrong one because nothing can tell it went missing.

The jobs are built **once, before any writer starts**. A lesson node that loaded the
course itself would be reading the tree while other lessons write into it, which is the
exact overlap this arrangement exists to avoid.
"""

import asyncio

from langchain_core.runnables import RunnableConfig

from stay.agents import wave as agents
from stay.constants import sort_terms
from stay.graph.state import CourseState
from stay.schemas import Exercises, Glossary, GlossaryFragment, MergedGlossaryTerm, Quiz
from stay.store import artefact_path, exists, load_course, write_text
from stay.store.persist import commit, log, persist, refresh


async def collect_lessons(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    """Read the tree once and turn it into one self-contained job per lesson.

    Everything a writer could otherwise only learn by reading another lesson goes in
    here: the misconception it must correct, the titles of the lessons it cites, the
    terms earlier lessons already defined. Whatever is left out, the writer invents.
    """
    slug = state["slug"]
    course = load_course(slug)
    assert course is not None

    missing = [
        name
        for name in ("audience", "outcomes", "assessment")
        if getattr(course, name) is None
    ]
    if missing:
        return {"blocked": f"the wave needs {', '.join(missing)}, which are not on disk"}

    unplanned = [le.id for le in course.lessons if le.plan is None]
    if unplanned:
        return {"blocked": f"every lesson needs a plan; {', '.join(unplanned)} have none"}

    profile = course.audience.learner_profile.model_dump(exclude_none=True)
    outcomes_by_lesson = {
        entry.id: [o.model_dump(exclude_none=True) for o in entry.outcomes]
        for entry in course.outcomes.lessons
    }
    titles = {le.id: le.title for le in course.lessons}

    established: list[dict] = []
    jobs: list[dict] = []
    for lesson in course.lessons:
        plan = lesson.plan
        jobs.append(
            {
                "slug": slug,
                "lesson": {"id": lesson.id, "title": lesson.title},
                "paths": lesson.paths,
                "plan": plan.model_dump(exclude_none=True),
                "outcomes": outcomes_by_lesson.get(lesson.id, []),
                "formative": [
                    item.model_dump(exclude_none=True)
                    for item in course.assessment.formative
                    if item.id.startswith(f"{lesson.id}-a")
                ],
                "profile": profile,
                "corrects": [
                    m.model_dump(exclude_none=True)
                    for m in course.audience.learner_profile.common_misconceptions
                    if m.address_in == lesson.id
                ],
                "misconceptions": [
                    m.model_dump(exclude_none=True)
                    for m in course.audience.learner_profile.common_misconceptions
                ],
                "referenced": [
                    {"id": ref, "title": titles.get(ref, ref)}
                    for ref in plan.lesson.references_previous
                ],
                # A copy, taken before this lesson's own terms are added: a lesson must
                # not be told it may assume the vocabulary it is about to introduce.
                "established": list(established),
            }
        )
        established.append(
            {"lesson": lesson.id, "terms": plan.lesson.terminology_introduced}
        )

    # `None` clears the accumulating channels. A thread is a course, so a second
    # `course write` would otherwise inherit the first run's file list.
    return {"lesson_jobs": jobs, "written": None, "notes": None, "blocked": None}


async def write_lesson(job: dict, config: RunnableConfig | None = None) -> CourseState:
    """One lesson's three artefacts, produced concurrently.

    Three calls rather than one because they are three different jobs, and because the
    quiz must not see the prose -- if it did it could only test what the prose covered.
    Each is skipped independently if its file exists, so a crash halfway through the
    wave costs only what was in flight.

    `config` is threaded into every call explicitly. `asyncio.gather` does not propagate
    it, so without this the three calls become three orphan traces hanging off nothing.
    """
    slug = job["slug"]
    lesson_id = job["lesson"]["id"]
    paths = job["paths"]

    async def prose() -> tuple[list[str], list[str]]:
        if exists(slug, paths["content"]) and exists(slug, paths["glossary"]):
            return [], []
        result = await agents.write_prose(job, config=config)
        written = [
            write_text(slug, paths["content"], result.markdown.rstrip("\n") + "\n"),
            persist(
                slug,
                paths["glossary"],
                GlossaryFragment(lesson=lesson_id, terms=result.terms),
            ),
        ]
        return written, ([f"{lesson_id} prose: {result.notes}"] if result.notes else [])

    async def exercises() -> tuple[list[str], list[str]]:
        if exists(slug, paths["exercises"]):
            return [], []
        result = await agents.write_exercises(job, config=config)
        written = [
            persist(
                slug,
                paths["exercises"],
                Exercises(lesson=lesson_id, exercises=result.exercises),
            )
        ]
        return written, ([f"{lesson_id} exercises: {result.notes}"] if result.notes else [])

    async def quiz() -> tuple[list[str], list[str]]:
        if exists(slug, paths["quiz"]):
            return [], []
        result = await agents.write_quiz(job, config=config)
        written = [persist(slug, paths["quiz"], Quiz(lesson=lesson_id, items=result.items))]
        return written, ([f"{lesson_id} quiz: {result.notes}"] if result.notes else [])

    results = await asyncio.gather(prose(), exercises(), quiz())

    # Sorted so two identical runs produce identical run logs and identical diffs.
    # Fan-in order is completion order, which is not stable.
    written = sorted(path for paths_, _ in results for path in paths_)
    notes = [note for _, notes_ in results for note in notes_]
    return {"written": written, "notes": notes}


async def write_capstone(job: dict, config: RunnableConfig | None = None) -> CourseState:
    """The capstone, alongside the lessons rather than after them.

    It reads the curriculum, the assessment and the plans -- all settled before the wave
    starts -- and never the prose or the merged glossary. That is why it marks in the
    vocabulary of `terminology_introduced` rather than of `glossary.yaml`, which does
    not exist yet while it works.
    """
    slug = job["slug"]
    path = artefact_path("project")
    if exists(slug, path):
        return {}

    course = load_course(slug)
    assert course is not None

    result = await agents.write_capstone(
        {
            "curriculum": course.curriculum.model_dump(exclude_none=True),
            "assessment": course.assessment.model_dump(exclude_none=True),
            "profile": course.audience.learner_profile.model_dump(exclude_none=True),
            "plans": [
                le.plan.model_dump(exclude_none=True) for le in course.lessons if le.plan
            ],
        },
        config=config,
    )

    from stay.schemas import Project

    written = persist(
        slug,
        path,
        Project(project=result.project, milestones=result.milestones, rubric=result.rubric),
    )
    return {
        "written": [written],
        "notes": [f"capstone: {result.notes}"] if result.notes else [],
    }


async def gather(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """The barrier. Everything below here writes files the wave must not touch.

    `defer=True` on this node is what makes it run once, after every pending branch,
    rather than once per arriving branch.
    """
    written = state.get("written") or []
    if written:
        log(
            state["slug"],
            "wave",
            f"{len(written)} files written across {len(state.get('lesson_jobs') or [])} lessons",
        )
    # The jobs carried a copy of every plan. Cleared so they do not sit in the
    # checkpoint until the thread is deleted.
    return {"lesson_jobs": []}


async def merge_glossary(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    """Collect every fragment into one sorted glossary, setting `first_used`.

    Written by the pipeline and never by an agent, for the reason the whole barrier
    exists: four writers re-sorting one file lose each other's terms without any of them
    failing. Only the pipeline knows the lesson order, which is what `first_used` means.

    A term claimed by two lessons keeps the earlier one. That is a defect the validator
    reports against the plans; resolving it here silently would hide it.
    """
    slug = state["slug"]
    course = load_course(slug)
    assert course is not None

    seen: dict[str, MergedGlossaryTerm] = {}
    for lesson in course.lessons:  # manifest order is teaching order
        if lesson.glossary is None:
            continue
        for term in lesson.glossary.terms:
            if term.term in seen:
                continue
            seen[term.term] = MergedGlossaryTerm(
                term=term.term,
                definition=term.definition,
                aliases=term.aliases,
                first_used=lesson.id,
            )

    if not seen:
        return {}

    order = sort_terms(list(seen))
    merged = Glossary(terms=[seen[term] for term in order])
    written = persist(slug, artefact_path("glossary"), merged)
    log(slug, "glossary-merge", f"{len(order)} terms")
    return {"written": [written]}


async def land_manifest(
    state: CourseState, config: RunnableConfig | None = None
) -> CourseState:
    """Record what the wave wrote, then reproject the manifest.

    In that order, and the order is the argument. The manifest's statuses are a
    projection of the hash ledger, so reprojecting before recording would publish
    yesterday's answer -- and the manifest would claim the glossary was current a moment
    before it became so.
    """
    slug = state["slug"]
    written = sorted(set(state.get("written") or []))
    if written:
        commit(slug, written)
    else:
        refresh(slug)
    return {}


async def validate(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
    """Every mechanical rule, over the finished tree.

    `--strict` is not used here: the wave may legitimately have left a course partway,
    and a transient state is not a defect until the run is over. The repair loop is
    routed from the failures, which are the ones that are defects either way.
    """
    from stay.store import course_dir
    from stay.validate import validate_course

    report = validate_course(course_dir(state["slug"]))
    failures = report.failures()
    if failures:
        log(state["slug"], "validate", f"{len(failures)} defects")
    return {"defects": len(failures)}
