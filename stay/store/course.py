"""The whole course, read once.

Why one loader rather than each stage reading what it needs: two reasons that pull the
same way. During the wave, several writers run at once, and a stage that loaded the
tree for itself would be reading a directory another stage is writing into -- the
overlap the wave is arranged to avoid. And a course is nineteen files; reading it once
per stage is nineteen times the syscalls for the same answer.

`problems` is the load-bearing part. A file that exists but fails its schema becomes a
recorded problem and reads as absent, so **one broken artefact is a reported defect
rather than a dead pipeline**. That is what makes `extra="forbid"` safe to have on the
models at all: a course written by v1 or v2 may carry a field this schema has not
learned about, and the answer to that is a line in a defect list, not a traceback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from stay.schemas import (
    Assessment,
    Audience,
    Curriculum,
    Exercises,
    Glossary,
    GlossaryFragment,
    LessonPlan,
    Outcomes,
    Project,
    Quiz,
)
from stay.schemas.course import CourseManifest, ManifestLesson, ManifestModule
from stay.store.files import ArtefactError, exists, read_artefact, read_text_if_present
from stay.store.manifest import read_manifest_if_present
from stay.store.paths import artefact_path, course_dir, lesson_paths


@dataclass(slots=True)
class LoadedLesson:
    id: str
    title: str
    module: ManifestModule
    entry: ManifestLesson
    paths: dict[str, str]
    plan: LessonPlan | None = None
    content: str | None = None
    exercises: Exercises | None = None
    quiz: Quiz | None = None
    glossary: GlossaryFragment | None = None


@dataclass(slots=True)
class LoadedCourse:
    slug: str
    root: Path
    manifest: CourseManifest
    audience: Audience | None = None
    curriculum: Curriculum | None = None
    outcomes: Outcomes | None = None
    assessment: Assessment | None = None
    project: Project | None = None
    glossary: Glossary | None = None
    lessons: list[LoadedLesson] = field(default_factory=list)
    #: One per artefact that exists but would not load. Never raised past here.
    problems: list[ArtefactError] = field(default_factory=list)

    def lesson(self, lesson_id: str) -> LoadedLesson | None:
        return next((le for le in self.lessons if le.id == lesson_id), None)

    @property
    def lesson_order(self) -> list[str]:
        """Teaching order. Position in the manifest *is* the order."""
        return [le.id for le in self.lessons]


_TOP_LEVEL = {
    "audience": Audience,
    "curriculum": Curriculum,
    "outcomes": Outcomes,
    "assessment": Assessment,
    "project": Project,
    "glossary": Glossary,
}

_LESSON_ARTEFACTS = {
    "plan": LessonPlan,
    "exercises": Exercises,
    "quiz": Quiz,
    "glossary": GlossaryFragment,
}


def load_course(slug: str) -> LoadedCourse | None:
    """Everything under `courses/<slug>/`, or None if there is no manifest.

    None rather than an exception: "this course does not exist yet" is the normal
    state at the start of a run, and scaffolding is the caller's job.
    """
    manifest = read_manifest_if_present(slug)
    if manifest is None:
        return None

    course = LoadedCourse(slug=slug, root=course_dir(slug), manifest=manifest)

    for name, model in _TOP_LEVEL.items():
        relative = artefact_path(name)  # type: ignore[arg-type]
        if not exists(slug, relative):
            continue
        try:
            setattr(course, name, read_artefact(slug, relative, model))
        except ArtefactError as exc:
            course.problems.append(exc)

    for module in manifest.modules:
        for entry in module.lessons:
            paths = lesson_paths(module.id, module.slug, entry.id, entry.slug)
            lesson = LoadedLesson(
                id=entry.id, title=entry.title, module=module, entry=entry, paths=paths
            )
            for kind, model in _LESSON_ARTEFACTS.items():
                relative = paths[kind]
                if not exists(slug, relative):
                    continue
                try:
                    setattr(lesson, kind, read_artefact(slug, relative, model))
                except ArtefactError as exc:
                    course.problems.append(exc)
            lesson.content = read_text_if_present(slug, paths["content"])
            course.lessons.append(lesson)

    return course
