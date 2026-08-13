"""Staleness, derived rather than declared.

Why this file exists: v1 stored `current | stale | missing` in `course.yaml` and
required every agent to keep it honest. A stored flag can disagree with the disk in
either direction, and **a lost flip is invisible** -- nothing downstream can tell that
a status was never updated, which is worse than one that was updated wrongly.

Here each artefact records the hash of its own content and the hashes of the files it
was derived from at the moment it was written. Stale becomes a question rather than a
claim: rehash the inputs and see whether they still match.

Two consequences worth having:

- **Only direct inputs are recorded**, so a regeneration that reproduces its input
  stops the cascade there. Correcting a typo in `curriculum.yaml` no longer invalidates
  every lesson in the course when the outcomes come back byte-identical -- which is the
  over-cascade v1's table could not express.
- **A hand edit is visible.** An artefact whose own content hash no longer matches was
  changed by someone other than this pipeline. That is not an error, but the gate
  ledger needs to know, because approving a curriculum and then editing it should not
  leave the approval behind to wave the edit through.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from stay.schemas.course import TOP_LEVEL_ARTEFACTS, CourseManifest
from stay.store.files import hash_file
from stay.store.paths import HASHES_PATH, artefact_path, lesson_paths, resolve

LEDGER_VERSION = 1

Status = Literal["missing", "current", "stale"]


@dataclass(frozen=True, slots=True)
class Entry:
    #: The artefact's own content when this pipeline last wrote it.
    content: str
    #: What each of its direct inputs hashed to at that moment.
    inputs: dict[str, str] = field(default_factory=dict)
    written: str = ""


@dataclass(frozen=True, slots=True)
class Verdict:
    status: Status
    #: Which inputs have moved since this artefact was written.
    causes: tuple[str, ...] = ()
    #: True when the file itself differs from what this pipeline wrote -- a hand edit.
    edited: bool = False


def dependency_graph(manifest: CourseManifest) -> dict[str, list[str]]:
    """What each artefact was derived from. Direct inputs only.

    Transitivity is deliberately absent: `outcomes.yaml` lists `curriculum.yaml` and
    not `audience.yaml`, so a curriculum that is rewritten and comes back identical
    does not invalidate the outcomes at all.
    """
    audience = artefact_path("audience")
    curriculum = artefact_path("curriculum")
    outcomes = artefact_path("outcomes")
    assessment = artefact_path("assessment")

    graph: dict[str, list[str]] = {
        audience: [],
        curriculum: [audience],
        outcomes: [curriculum],
        assessment: [outcomes],
    }

    fragments: list[str] = []
    plans: list[str] = []
    for module in manifest.modules:
        for lesson in module.lessons:
            paths = lesson_paths(module.id, module.slug, lesson.id, lesson.slug)
            graph[paths["plan"]] = [curriculum, outcomes, assessment]
            for leaf in ("content", "glossary", "exercises", "quiz"):
                graph[paths[leaf]] = [paths["plan"]]
            fragments.append(paths["glossary"])
            plans.append(paths["plan"])

    graph[artefact_path("glossary")] = fragments

    # The capstone depends on every plan, not just on curriculum and assessment. It
    # has to mark in the vocabulary the plans settle, and it is the last place -- the
    # only place, for terms the final lesson introduces -- where a term can be met
    # again. A plan that changes its terminology can leave the rubric marking work in
    # words the course no longer teaches.
    graph[artefact_path("project")] = [curriculum, assessment, *plans]

    return graph


# ------------------------------------------------------------------------- ledger


def read_ledger(slug: str) -> dict[str, Entry]:
    path = resolve(slug, HASHES_PATH)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # A corrupt ledger is a lost cache, not a lost course: every artefact reads as
        # `current` and the tree still works. Failing here would make an unreadable
        # 200-byte file take down a course nothing is wrong with.
        return {}
    return {
        path_: Entry(
            content=entry.get("content", ""),
            inputs=entry.get("inputs", {}),
            written=entry.get("written", ""),
        )
        for path_, entry in raw.get("artefacts", {}).items()
    }


def write_ledger(slug: str, ledger: dict[str, Entry]) -> None:
    payload = {
        "version": LEDGER_VERSION,
        "artefacts": {
            path: {"content": e.content, "inputs": e.inputs, "written": e.written}
            for path, e in sorted(ledger.items())
        },
    }
    target = resolve(slug, HASHES_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def record(slug: str, manifest: CourseManifest, paths: list[str], *, when: str) -> None:
    """Note what these artefacts were derived from, as of now."""
    graph = dependency_graph(manifest)
    ledger = read_ledger(slug)
    for path in paths:
        content = hash_file(slug, path)
        if content is None:
            ledger.pop(path, None)
            continue
        inputs = {
            dep: dep_hash
            for dep in graph.get(path, [])
            if (dep_hash := hash_file(slug, dep)) is not None
        }
        ledger[path] = Entry(content=content, inputs=inputs, written=when)
    write_ledger(slug, ledger)


def classify(slug: str, manifest: CourseManifest) -> dict[str, Verdict]:
    """Ask, for every artefact in the graph, whether it is still current."""
    graph = dependency_graph(manifest)
    ledger = read_ledger(slug)
    now = {path: hash_file(slug, path) for path in graph}

    verdicts: dict[str, Verdict] = {}
    for path in graph:
        content = now[path]
        if content is None:
            verdicts[path] = Verdict("missing")
            continue

        entry = ledger.get(path)
        if entry is None:
            # On disk but not in the ledger. A course authored by v1 or v2 is the
            # normal case, so it reads as current rather than as unknown -- which is
            # what lets an existing tree load without a migration step.
            verdicts[path] = Verdict("current")
            continue

        causes = tuple(
            dep
            for dep, was in sorted(entry.inputs.items())
            if now.get(dep, hash_file(slug, dep)) != was
        )
        # An input that has since been deleted also counts as moved.
        missing_inputs = tuple(
            dep
            for dep in graph.get(path, [])
            if dep in entry.inputs and hash_file(slug, dep) is None
        )
        causes = tuple(sorted(set(causes) | set(missing_inputs)))
        verdicts[path] = Verdict(
            status="stale" if causes else "current",
            causes=causes,
            edited=content != entry.content,
        )
    return verdicts


def project_statuses(slug: str, manifest: CourseManifest) -> CourseManifest:
    """Rewrite the manifest's status fields from the ledger.

    This is what makes `course.yaml` a projection rather than a source of truth. The
    shape is untouched, so the viewer neither knows nor cares.
    """
    verdicts = classify(slug, manifest)
    updated = manifest.model_copy(deep=True)

    for name in TOP_LEVEL_ARTEFACTS:
        entry = updated.artefacts.get(name)
        if entry is not None:
            entry.status = verdicts.get(entry.path, Verdict("missing")).status

    for module in updated.modules:
        for lesson in module.lessons:
            for kind in ("plan", "content", "exercises", "quiz"):
                ref = getattr(lesson, kind)
                ref.status = verdicts.get(ref.path, Verdict("missing")).status

    updated.course.status = course_status_of(updated)
    return updated


def course_status_of(manifest: CourseManifest) -> str:
    """`draft` until the curriculum exists, `planned` once every plan is current,
    `authored` once every lesson's content is too."""
    lessons = manifest.lessons()
    if not lessons:
        return "draft"
    if any(le.plan.status != "current" for le in lessons):
        return "draft"
    if all(le.content.status == "current" for le in lessons):
        return "authored"
    return "planned"


def adopt(slug: str, manifest: CourseManifest, *, when: str) -> None:
    """Declare the tree consistent as it stands.

    For a course this pipeline did not write, or one edited by hand on purpose. It
    rebuilds the ledger from the disk, which means "stale" stops being claimed about
    files a person has already reconciled.
    """
    record(slug, manifest, list(dependency_graph(manifest)), when=when)


def forget(slug: str) -> None:
    resolve(slug, HASHES_PATH).unlink(missing_ok=True)
