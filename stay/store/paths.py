"""Where everything lives.

Why this file exists: every path in the pipeline resolves against the *project root*,
not the working directory. v2 needed that because `mastra dev` bundles into
`.mastra/output` and serves from there, so relative paths gave the terminal and the
studio a courses tree each and neither could see the other's work. There is no bundler
here, but the reason survives in a different form: `course validate` is run from
wherever the user happens to be, and a graph node has no working directory at all.
"""

from __future__ import annotations

import os
from pathlib import Path

from stay.schemas.course import TopLevelArtefact

MANIFEST_PATH = "course.yaml"
STATE_DIR = ".state"
RUN_LOG_PATH = f"{STATE_DIR}/run-log.md"
HASHES_PATH = f"{STATE_DIR}/hashes.json"
GATES_PATH = f"{STATE_DIR}/gates.json"

_ARTEFACT_FILES: dict[str, str] = {
    "audience": "audience.yaml",
    "curriculum": "curriculum.yaml",
    "outcomes": "outcomes.yaml",
    "assessment": "assessment.yaml",
    "project": "project.yaml",
    "glossary": "glossary.yaml",
}


def project_root() -> Path:
    """The directory holding `pyproject.toml`, or `$STAY_ROOT` if set.

    Walking up rather than using `__file__`'s parent directly, so an editable install
    and a checkout behave the same.
    """
    override = os.environ.get("STAY_ROOT")
    if override:
        return Path(override).resolve()
    here = Path(__file__).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return Path.cwd()


def courses_root() -> Path:
    """`courses/` -- overridable, because the viewer and the tests both point elsewhere."""
    override = os.environ.get("COURSES_DIR")
    return Path(override).resolve() if override else project_root() / "courses"


def course_dir(slug: str) -> Path:
    return courses_root() / slug


def resolve(slug: str, relative: str) -> Path:
    """A course-relative path, resolved and confined to that course.

    The confinement is not paranoia about the model: `path` fields in `course.yaml`
    are data, a hand-edited manifest is expected, and a `../` in one of them would
    otherwise let a write land anywhere. The viewer refuses the same escape for the
    same reason.
    """
    root = course_dir(slug).resolve()
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"{relative!r} escapes the course directory")
    return target


def artefact_path(name: TopLevelArtefact) -> str:
    return _ARTEFACT_FILES[name]


def module_dir(module_id: str, module_slug: str) -> str:
    return f"modules/{module_id}-{module_slug}"


def lesson_paths(
    module_id: str, module_slug: str, lesson_id: str, lesson_slug: str
) -> dict[str, str]:
    """The five files a lesson owns, keyed as the manifest keys them.

    `glossary` is here but is *not* in the manifest: the fragment is an implementation
    detail of the wave, deleted by nothing and read only by the merge step. It gets a
    path so the writer and the merger agree on one without either passing it around.
    """
    stem = f"{module_dir(module_id, module_slug)}/{lesson_id.split('-')[1]}-{lesson_slug}"
    return {
        "plan": f"{stem}.plan.yaml",
        "content": f"{stem}.md",
        "exercises": f"{stem}.exercises.yaml",
        "quiz": f"{stem}.quiz.yaml",
        "glossary": f"{stem}.glossary.yaml",
    }


def list_course_slugs() -> list[str]:
    root = courses_root()
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
