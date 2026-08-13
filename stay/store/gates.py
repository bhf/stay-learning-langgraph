"""Approvals, written down and signed against what they covered.

Why a ledger when the checkpointer would remember the decision: three things a
checkpoint cannot do.

1. **It records the hash of every file the gate covered.** A checkpoint records that
   an approval happened; only this records what it was *about*. Approving a curriculum
   and then editing it by hand must not leave the approval behind to wave the edit
   through -- so an approval stops counting in three cases: never answered, answered
   no, or answered about files that have since changed. The third is the one worth
   having.
2. **It is in git beside the course**, readable by a reviewer with none of this
   installed -- the same property that makes the courses themselves files.
3. **Deleting `.runs/` is a cache eviction, not a withdrawal of consent.**

v2 needed this because its pipeline was three processes and an approval given to the
first was gone by the third. That reason is gone here -- one graph, one thread -- and
the ledger stays anyway, because none of the three above depended on it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from stay.schemas.course import CourseManifest
from stay.store.files import hash_file
from stay.store.paths import GATES_PATH, lesson_paths, resolve

LEDGER_VERSION = 1

GateName = Literal["design", "plan"]

#: In the order a run meets them. `first_unmet` reports the earliest failure, because
#: telling someone the plan gate is unmet when the design gate is too sends them to
#: the wrong place.
GATE_ORDER: tuple[GateName, ...] = ("design", "plan")


@dataclass(frozen=True, slots=True)
class Decision:
    approved: bool
    at: str
    comment: str | None = None
    #: Path -> hash, for every file this decision was made about.
    covered: dict[str, str] | None = None


@dataclass(frozen=True, slots=True)
class GateCheck:
    met: bool
    reason: str = ""
    #: Files that moved after the approval. Non-empty only when `met` is False and the
    #: gate was in fact approved.
    moved: tuple[str, ...] = ()


def covered_by(manifest: CourseManifest, gate: GateName) -> list[str]:
    """Which files a gate's approval is a statement about.

    The design gate covers the four artefacts approved at it. The plan gate covers
    those *and* every lesson plan, because approving the plans while the assessment
    they were written against has changed underneath is exactly the thing the hashes
    are there to catch.
    """
    design = [
        entry.path
        for name in ("audience", "curriculum", "outcomes", "assessment")
        if (entry := manifest.artefacts.get(name)) is not None
    ]
    if gate == "design":
        return design
    plans = [
        lesson_paths(module.id, module.slug, lesson.id, lesson.slug)["plan"]
        for module in manifest.modules
        for lesson in module.lessons
    ]
    return [*design, *plans]


def read_gates(slug: str) -> dict[str, Decision]:
    path = resolve(slug, GATES_PATH)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # Unlike the hash ledger, an unreadable gate file must NOT read as "fine".
        # Consent that cannot be produced has not been given.
        return {}
    return {
        name: Decision(
            approved=bool(entry.get("approved")),
            at=entry.get("at", ""),
            comment=entry.get("comment"),
            covered=entry.get("covered"),
        )
        for name, entry in raw.get("gates", {}).items()
    }


def record_gate(
    slug: str,
    manifest: CourseManifest,
    gate: GateName,
    *,
    approved: bool,
    when: str,
    comment: str | None = None,
) -> None:
    gates = read_gates(slug)
    gates[gate] = Decision(
        approved=approved,
        at=when,
        comment=comment,
        covered={
            path: h
            for path in covered_by(manifest, gate)
            if (h := hash_file(slug, path)) is not None
        },
    )
    payload = {
        "version": LEDGER_VERSION,
        "gates": {
            name: {
                "approved": d.approved,
                "at": d.at,
                **({"comment": d.comment} if d.comment else {}),
                "covered": d.covered or {},
            }
            for name, d in sorted(gates.items())
        },
    }
    target = resolve(slug, GATES_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def check_gate(slug: str, manifest: CourseManifest, gate: GateName) -> GateCheck:
    """The three ways an approval stops counting."""
    decision = read_gates(slug).get(gate)
    if decision is None:
        return GateCheck(False, f"the {gate} gate has not been answered")
    if not decision.approved:
        return GateCheck(False, f"the {gate} gate was declined on {decision.at}")

    moved = tuple(
        path
        for path, was in sorted((decision.covered or {}).items())
        if hash_file(slug, path) != was
    )
    if moved:
        return GateCheck(
            False,
            f"the {gate} gate was approved on {decision.at}, but "
            f"{len(moved)} file{'' if len(moved) == 1 else 's'} it covered "
            "changed afterwards",
            moved=moved,
        )
    return GateCheck(True)


def first_unmet(slug: str, manifest: CourseManifest, gates: tuple[GateName, ...]) -> str | None:
    """The earliest gate standing in the way, phrased for a person, or None."""
    for gate in gates:
        result = check_gate(slug, manifest, gate)
        if not result.met:
            detail = ""
            if result.moved:
                shown = ", ".join(result.moved[:3])
                more = f" and {len(result.moved) - 3} more" if len(result.moved) > 3 else ""
                detail = f" ({shown}{more})"
            return f"{result.reason}{detail}. {how_to_clear(slug, gate)}"
    return None


def how_to_clear(slug: str, gate: GateName) -> str:
    command = "new" if gate == "design" else "plan"
    return (
        f"Run `course {command} {slug}` and answer it, "
        f"or `course resume {slug} --approved true`."
    )
