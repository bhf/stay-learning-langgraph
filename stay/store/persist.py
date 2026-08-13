"""The one write path.

Every artefact reaches disk through `commit`, and that is not tidiness: writing a file
and recording what it was derived from have to happen together, or the hash ledger
starts describing a tree that no longer exists. A stage that wrote a file itself and
forgot to record it would leave an artefact permanently reading as `current` no matter
what changed underneath it -- which is exactly the failure mode of v1's stored statuses
that the ledger exists to remove.

`commit` takes *paths*, not contents, and re-reads them. v2's argument, kept: it keeps
a copy of every lesson out of the run store, and it is the more honest hash -- of the
bytes that are there, rather than of the bytes we believe we wrote.
"""

from __future__ import annotations

from datetime import date

from stay.schemas.common import Artefact
from stay.store.files import read_text_if_present, write_artefact, write_text
from stay.store.hashes import project_statuses, record
from stay.store.manifest import read_manifest, write_manifest
from stay.store.paths import RUN_LOG_PATH


def today() -> str:
    return date.today().isoformat()


def persist(slug: str, relative: str, model: Artefact) -> str:
    """Write one artefact and hand back its path, for a later `commit`.

    Deliberately does not commit. During the wave several writers run at once and each
    knows only its own file; the ledger and the manifest are written once, afterwards,
    by the step that gathers them. Four agents re-recording one ledger lose each
    other's entries without any of them failing.
    """
    return write_artefact(slug, relative, model)


def commit(slug: str, paths: list[str], *, when: str | None = None) -> None:
    """Record what these files were derived from, then reproject the manifest.

    In that order. The manifest's statuses are a projection of the ledger, so
    reprojecting before recording would publish yesterday's answer.
    """
    manifest = read_manifest(slug)
    record(slug, manifest, paths, when=when or today())
    refresh(slug)


def refresh(slug: str) -> None:
    """Rewrite `course.yaml` from the ledger.

    Idempotent, and cheap enough to call after anything. `updated` moves only when a
    status actually changed, so a no-op refresh does not produce a diff -- which is
    what keeps "regenerating one quiz leaves the other files byte-identical" true.
    """
    manifest = read_manifest(slug)
    projected = project_statuses(slug, manifest)
    if projected.model_dump() == manifest.model_dump():
        return
    projected.course.updated = today()
    write_manifest(slug, projected)


def log(slug: str, stage: str, summary: str) -> None:
    """Append one line to `.state/run-log.md`.

    Append-only and never reordered, because it is the only record of what happened in
    what order that survives the run store being deleted. v1 kept the same file for the
    same reason, and its format is unchanged so a course written by either pipeline
    reads the same way.

    Written by the graph, never by an agent -- four wave agents appending to one file
    lose each other's lines without any of them failing.
    """
    existing = read_text_if_present(slug, RUN_LOG_PATH) or ""
    line = f"- {today()} | {stage} | {summary}\n"
    write_text(slug, RUN_LOG_PATH, existing + line)
