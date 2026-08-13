"""`course.yaml`, read and written by hand.

Why by hand: the viewer's fixtures and both earlier pipelines use flow mappings for
the artefact refs (`{ path: audience.yaml, status: current }`), and round-tripping
through a generic serialiser would reformat every course in the repository the first
time this pipeline touched one. v2's `stringifyManifest` is already hand-rolled, so
byte parity is a line-for-line port rather than a reverse-engineering exercise.

Three details are load-bearing and look like style:

- **`modules: []` is explicit.** A bare `modules:` reads back as null rather than as
  no modules, the schema rejects it, and a course could not be scaffolded before it
  had been planned.
- **A blank line between modules.** It is what makes a manifest diff readable when a
  module is inserted, which is the diff a person actually reviews.
- **Quoting is delegated to PyYAML.** A hand-rolled "does this need quotes" check
  misses the cases that matter: a leading dash, a trailing colon, a bare `yes`.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

import yaml

from stay.constants import SCHEMA_VERSION
from stay.schemas.course import (
    TOP_LEVEL_ARTEFACTS,
    ArtefactRef,
    CourseManifest,
    CourseMeta,
    ManifestLesson,
    ManifestModule,
)
from stay.schemas.curriculum import Curriculum
from stay.store.files import ArtefactDumper, read_artefact, read_artefact_if_present, write_text
from stay.store.paths import MANIFEST_PATH, lesson_paths


def read_manifest(slug: str) -> CourseManifest:
    return read_artefact(slug, MANIFEST_PATH, CourseManifest)


def read_manifest_if_present(slug: str) -> CourseManifest | None:
    return read_artefact_if_present(slug, MANIFEST_PATH, CourseManifest)


def write_manifest(slug: str, manifest: CourseManifest) -> str:
    write_text(slug, MANIFEST_PATH, dump_manifest(manifest))
    return MANIFEST_PATH


def _scalar(value: str) -> str:
    """Let PyYAML decide whether this needs quoting."""
    return yaml.dump(
        value, Dumper=ArtefactDumper, width=10**6, default_flow_style=True, allow_unicode=True
    ).strip().removesuffix("...").strip()


def _ref(entry: ArtefactRef) -> str:
    return f"{{ path: {entry.path}, status: {entry.status} }}"


def dump_manifest(manifest: CourseManifest) -> str:
    course = manifest.course
    lines: list[str] = [f"schema_version: {SCHEMA_VERSION}", "", "course:"]

    lines.append(f"  slug: {course.slug}")
    lines.append(f"  title: {_scalar(course.title)}")
    if course.subtitle:
        lines.append(f"  subtitle: {_scalar(course.subtitle)}")
    lines.append(f"  language: {course.language}")
    lines.append(f"  status: {course.status}")
    # Bare, not quoted: YAML reads these back as dates and every existing course
    # writes them this way.
    lines.append(f"  created: {course.created}")
    lines.append(f"  updated: {course.updated}")

    lines += ["", "artefacts:"]
    for name in TOP_LEVEL_ARTEFACTS:
        entry = manifest.artefacts.get(name)
        if entry is not None:
            lines.append(f"  {name}: {_ref(entry)}")

    lines += ["", "modules: []" if not manifest.modules else "modules:"]
    for index, module in enumerate(manifest.modules):
        if index > 0:
            lines.append("")
        lines.append(f"  - id: {module.id}")
        lines.append(f"    slug: {module.slug}")
        lines.append(f"    title: {_scalar(module.title)}")
        lines.append("    lessons:")
        for lesson in module.lessons:
            lines.append(f"      - id: {lesson.id}")
            lines.append(f"        slug: {lesson.slug}")
            lines.append(f"        title: {_scalar(lesson.title)}")
            lines.append(f"        plan: {_ref(lesson.plan)}")
            lines.append(f"        content: {_ref(lesson.content)}")
            lines.append(f"        exercises: {_ref(lesson.exercises)}")
            lines.append(f"        quiz: {_ref(lesson.quiz)}")

    return "\n".join(lines) + "\n"


def slugify(value: str) -> str:
    """A slug that is safe as a directory name and stable enough to keep."""
    text = unicodedata.normalize("NFKD", value.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60]
    return text.rstrip("-")


def skeleton_from_curriculum(
    curriculum: Curriculum, existing: CourseManifest | None = None
) -> list[ManifestModule]:
    """Build the module and lesson skeleton.

    Every artefact starts `missing`; the hash ledger projects real statuses over it
    once files exist.

    **A slug already in the manifest wins over a freshly derived one**, and that is
    the whole reason `existing` is a parameter. A slug is a filename, and re-running
    the curriculum designer on a course that already has one would otherwise rename
    every file in it -- turning a two-line curriculum edit into a whole-tree diff and
    orphaning every artefact the hash ledger had recorded.

    Nor is a slug merely a slugified title. The fixture course names a lesson
    "What TLS proves and what it leaves visible" and files it under
    `l03-what-tls-proves`, because a filename that is a whole sentence is a filename
    nobody can read. `slugify` is the fallback for a lesson that has no slug yet, not
    the definition of what one is.
    """
    known_modules = {m.id: m for m in existing.modules} if existing else {}
    known_lessons = (
        {le.id: le for m in existing.modules for le in m.lessons} if existing else {}
    )

    modules: list[ManifestModule] = []
    for module in curriculum.modules:
        previous = known_modules.get(module.id)
        module_slug = previous.slug if previous else slugify(module.title)
        lessons: list[ManifestLesson] = []
        for lesson in module.lessons:
            was = known_lessons.get(lesson.id)
            lesson_slug = was.slug if was else slugify(lesson.title)
            paths = lesson_paths(module.id, module_slug, lesson.id, lesson_slug)
            lessons.append(
                ManifestLesson(
                    id=lesson.id,
                    slug=lesson_slug,
                    title=lesson.title,
                    plan=ArtefactRef(path=paths["plan"]),
                    content=ArtefactRef(path=paths["content"]),
                    exercises=ArtefactRef(path=paths["exercises"]),
                    quiz=ArtefactRef(path=paths["quiz"]),
                )
            )
        modules.append(
            ManifestModule(id=module.id, slug=module_slug, title=module.title, lessons=lessons)
        )
    return modules


def blank_manifest(
    slug: str, title: str, *, language: str = "en", today: str | None = None
) -> CourseManifest:
    """A course that exists and contains nothing yet.

    Every artefact is listed and every one is `missing`. Listing them up front is what
    lets the router ask "what is the next required stage" of the manifest rather than
    of the filesystem.
    """
    stamp = today or date.today().isoformat()
    from stay.store.paths import artefact_path

    return CourseManifest(
        course=CourseMeta(
            slug=slug, title=title, language=language, status="draft", created=stamp, updated=stamp
        ),
        artefacts={
            name: ArtefactRef(path=artefact_path(name), status="missing")
            for name in TOP_LEVEL_ARTEFACTS
        },
        modules=[],
    )
