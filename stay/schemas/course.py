"""`course.yaml` -- the manifest the Astro viewer reads.

In v1 this was also the source of truth for staleness, and every agent was required to
keep its `status` fields honest by hand. Here it is a **projection**: the statuses are
derived from the content hashes in `.state/hashes.json` and rewritten whenever the tree
changes. A stored flag can disagree with the disk in either direction and a lost flip
is invisible; a hash cannot and is not.

The shape is unchanged from v1, deliberately, so the viewer in `web/` keeps working and
courses authored by either predecessor load without migration.
"""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import Field

from stay.schemas.common import (
    Artefact,
    ArtefactStatus,
    CourseStatus,
    IsoDate,
    LessonId,
    ModuleId,
    Slug,
    Text,
)

TopLevelArtefact = Literal[
    "audience", "curriculum", "outcomes", "assessment", "project", "glossary"
]
#: In pipeline order. `project` and `glossary` come last because both are written
#: during or after the wave rather than in the design spine.
TOP_LEVEL_ARTEFACTS: tuple[TopLevelArtefact, ...] = get_args(TopLevelArtefact)

#: The four files a lesson owns. `plan` is written serially; the other three are the
#: wave's, one agent each, and no two of them touch the same path.
LESSON_ARTEFACTS: tuple[str, ...] = ("plan", "content", "exercises", "quiz")


class ArtefactRef(Artefact):
    path: str
    status: ArtefactStatus = "missing"


class ManifestLesson(Artefact):
    id: LessonId
    slug: Slug
    title: Text
    plan: ArtefactRef
    content: ArtefactRef
    exercises: ArtefactRef
    quiz: ArtefactRef


class ManifestModule(Artefact):
    id: ModuleId
    slug: Slug
    title: Text
    lessons: list[ManifestLesson] = Field(min_length=1)


class CourseMeta(Artefact):
    slug: Slug
    title: Text
    subtitle: Text | None = None
    language: Text = "en"
    status: CourseStatus = "draft"
    created: IsoDate
    updated: IsoDate


class CourseManifest(Artefact):
    course: CourseMeta
    artefacts: dict[TopLevelArtefact, ArtefactRef] = Field(default_factory=dict)
    # Empty until the curriculum designer writes the skeleton. Serialised as an
    # explicit `modules: []` rather than a bare `modules:`, which would read back as
    # null and fail this schema -- so a course could not be scaffolded before it was
    # planned. See `store.manifest.dump_manifest`.
    modules: list[ManifestModule] = Field(default_factory=list)

    def lessons(self) -> list[ManifestLesson]:
        """Every lesson, in teaching order. Position in `modules` *is* the order."""
        return [lesson for module in self.modules for lesson in module.lessons]

    def lesson(self, lesson_id: str) -> ManifestLesson | None:
        return next((le for le in self.lessons() if le.id == lesson_id), None)
