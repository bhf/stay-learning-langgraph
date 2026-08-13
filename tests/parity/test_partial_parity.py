"""Tier 4: parity on courses that are half-written.

The fixture course is complete, so every check has its inputs and `--strict` output is
byte-identical to the default. That makes it a stable anchor and a blind spot at the
same time: **not one `transient=True` branch is exercised by Tiers 0-3.**

Which matters here more than it did in v1. v1's validator ran from a `PostToolUse`
hook, so it met partial courses constantly and the WARN path was covered by daily use.
This one is called at graph step boundaries -- including the design gate, which
validates before a single lesson has been planned. A half-written course is not an edge
case in this pipeline, it is the state most validations run against.

So: mutate the fixture, one artefact at a time, and require the same agreement. Each
cut below is a real moment in a run, named for the moment rather than for the file.
"""

from __future__ import annotations

import contextlib
import io
import itertools
import shutil
from collections import Counter
from pathlib import Path

import pytest
import yaml

from stay.validate import validate_course

from .conftest import FIXTURE, KNOWN_V1_BUGS, WORKSPACE


def _lesson_stems() -> list[str]:
    """Course-relative lesson paths without their suffix, read from the manifest.

    Derived rather than written down. A hardcoded slug that does not match the fixture
    deletes nothing, every cut silently becomes the complete course, and Tier 4 passes
    while testing exactly what Tiers 0-3 already did. Reading the manifest makes a
    wrong path a `KeyError` instead of a false green.
    """
    manifest = yaml.safe_load((WORKSPACE / FIXTURE / "course.yaml").read_text(encoding="utf-8"))
    return [
        lesson["content"]["path"].removesuffix(".md")
        for module in manifest["modules"]
        for lesson in module["lessons"]
    ]


LESSON_STEMS = _lesson_stems()
FIRST = LESSON_STEMS[0]
LESSON_SUFFIXES = (".md", ".quiz.yaml", ".exercises.yaml", ".glossary.yaml")

#: Each cut deletes what a course legitimately lacks at some point in a run.
#: `complete` is the control: no cut, so a failure there means the harness itself
#: diverges from `test_parity.py` rather than that a cut found something.
CUTS: dict[str, list[str]] = {
    "complete": [],
    # Between the wave finishing and the merge step running.
    "glossary-not-merged": ["glossary.yaml"],
    # The capstone is written alongside the lessons, so it is absent for most of the wave.
    "capstone-not-written": ["project.yaml"],
    # Mid-wave: one lesson's three artefacts land at different moments.
    "lesson-prose-missing": [f"{FIRST}.md"],
    "lesson-quiz-missing": [f"{FIRST}.quiz.yaml"],
    "lesson-exercises-missing": [f"{FIRST}.exercises.yaml"],
    # The whole lesson still in flight while its siblings are done.
    "whole-lesson-missing": [f"{FIRST}{suffix}" for suffix in LESSON_SUFFIXES],
    # At the plan gate: every plan exists, nothing the wave writes does.
    "nothing-written-yet": [
        "project.yaml",
        "glossary.yaml",
        *[f"{stem}{suffix}" for stem in LESSON_STEMS for suffix in LESSON_SUFFIXES],
    ],
}


@pytest.fixture
def mutated(tmp_path, monkeypatch, v1):
    """A throwaway workspace with some of the course removed.

    The whole workspace is copied, not just the course, because v1 resolves its Bloom
    verb data relative to the working directory. `symlinks=False` resolves the two
    symlinks into real files so the copy is self-contained.
    """

    counter = itertools.count()

    def build(cuts: list[str]):
        # A fresh directory per call: two tests below build several workspaces in one
        # test body, and reusing the path makes copytree raise rather than overwrite.
        root = tmp_path / f"workspace-{next(counter)}"
        shutil.copytree(WORKSPACE, root, symlinks=False)
        course = root / FIXTURE
        for relative in cuts:
            target = course / relative
            # Assert rather than skip. A cut naming a file the fixture does not have
            # would otherwise be a no-op, and a no-op cut is a test that passes by
            # not testing anything.
            assert target.exists(), f"cut names a file the fixture does not have: {relative}"
            target.unlink()
        monkeypatch.chdir(root)
        return root

    return build


def _reference(v1, strict: bool):
    report = v1.Report(verbose=False, strict=strict)
    with contextlib.redirect_stdout(io.StringIO()):
        v1.validate_course(FIXTURE, report)
    return report


def _keys(values) -> Counter[str]:
    return Counter(v for v in values if v not in KNOWN_V1_BUGS)


@pytest.mark.parametrize("cut", sorted(CUTS), ids=sorted(CUTS))
@pytest.mark.parametrize("strict", [False, True], ids=["default", "strict"])
def test_partial_course_parity(v1, mutated, cut, strict):
    """Same failures and same warnings, on a course that is not finished."""
    root: Path = mutated(CUTS[cut])
    expected = _reference(v1, strict)
    actual = validate_course(root / FIXTURE, strict=strict)

    got_fail = Counter(d.parity_key for d in actual.failures())
    want_fail = _keys(expected.failures)
    assert got_fail == want_fail, f"{cut}/{'strict' if strict else 'default'} failures differ"

    got_warn = Counter(d.parity_key for d in actual.warnings())
    want_warn = _keys(expected.warnings)
    assert got_warn == want_warn, f"{cut}/{'strict' if strict else 'default'} warnings differ"


@pytest.mark.parametrize("cut", sorted(CUTS), ids=sorted(CUTS))
def test_partial_course_pass_count(v1, mutated, cut):
    """The same rules ran, not merely the same ones failed."""
    root: Path = mutated(CUTS[cut])
    expected = _reference(v1, False)
    actual = validate_course(root / FIXTURE)
    # The glossary-sort exemption only converts a defect into a pass where the file it
    # is about still exists.
    converted = len(KNOWN_V1_BUGS & set(expected.failures))
    assert actual.passed == expected.passed + converted


def test_the_cuts_actually_exercise_the_warn_path(v1, mutated):
    """The point of this module, asserted rather than assumed.

    If no cut ever produces a warning then Tier 4 is running the same code path as
    Tiers 0-3 with extra steps, and the WARN/`--strict` distinction stays untested.
    """
    seen = 0
    for cut in CUTS.values():
        mutated(cut)
        seen += len(validate_course(Path.cwd() / FIXTURE).warnings())
    assert seen > 0, "no cut produced a warning; the transient branches are still untested"


def test_strict_promotes_warnings_to_failures(v1, mutated):
    """`--strict` is the only thing that separates the two severities.

    Asserted on a course that actually has warnings, which is why it lives here and
    not beside the complete-fixture tests.
    """
    for cut in CUTS.values():
        root = mutated(cut)
        default = validate_course(root / FIXTURE, strict=False)
        strict = validate_course(root / FIXTURE, strict=True)
        if not default.warnings():
            continue
        assert len(strict.failures()) == len(default.failures()) + len(default.warnings())
        assert strict.warnings() == []
        # Same defects either way -- only their severity moved.
        assert {d.parity_key for d in strict.defects} == {d.parity_key for d in default.defects}
        return
    pytest.fail("no cut produced a warning; cannot test the strict promotion")
