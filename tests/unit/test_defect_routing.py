"""The owner table has to keep up with the rules.

v2's `owner` field drifted into decoration because nothing checked it: `defect.ts`
said the repair loop routed on it and `repair.ts` routed on file paths instead, and
no test could tell. These are the tests that would have caught that.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path

import pytest

from stay.validate.defect import OWNER_BY_CODE, REPAIRABLE, Defect, Owner, Report

RULES = Path(__file__).resolve().parents[2] / "stay" / "validate" / "rules.py"


@functools.cache
def emitted_codes() -> frozenset[str]:
    """Every literal a rule body passes as `check()`'s `code` argument.

    Parsed rather than grepped. A regex over 1500 lines of multi-line calls
    under-detects, and an under-detecting scraper makes the "no dead entries" test
    report false positives *and* the "every code is owned" test miss real gaps --
    it fails open in one direction and closed in the other. The AST is exact.
    """
    tree = ast.parse(RULES.read_text(encoding="utf-8"))
    codes: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "check"):
            continue
        # check(ok, code, message, ...) -- the code is the second positional.
        if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
            value = node.args[1].value
            if isinstance(value, str):
                codes.add(value)
    return frozenset(codes)


def test_every_emitted_code_has_an_owner():
    """A new rule with a new code must say who answers for it.

    Without this, an unmapped code silently becomes PIPELINE -- which reads as
    "nothing can fix this" and would quietly make a repairable defect unrepairable.
    """
    unmapped = sorted(emitted_codes() - set(OWNER_BY_CODE))
    assert not unmapped, f"codes with no owner: {unmapped}"


def test_owner_table_has_no_dead_entries():
    """A code no rule emits any more is a mapping nobody maintains.

    `err` is exempt: `stay.validate.validate_course` raises it when the validator
    itself stops, which is outside `rules.py` by construction.
    """
    dead = sorted(set(OWNER_BY_CODE) - emitted_codes() - {"err"})
    assert not dead, f"owner table maps codes the rules never emit: {dead}"


@pytest.mark.parametrize(
    ("code", "owner"),
    [("md", Owner.CONTENT), ("ex", Owner.EXERCISES), ("qz", Owner.QUIZ), ("prj", Owner.PROJECT)],
)
def test_repairable_codes_route_to_repairable_owners(code, owner):
    """The four the repair loop actually dispatches on.

    Pinned individually because these are the mappings with consequences: get one
    wrong and a fixable defect is reported and abandoned, or an approved artefact is
    silently rewritten.
    """
    assert OWNER_BY_CODE[code] is owner
    assert owner in REPAIRABLE


def test_gated_artefacts_are_never_repairable():
    """Everything approved at a gate is reported, never auto-fixed.

    Silently editing an approved artefact turns the approval into a signature on a
    document that has since changed.
    """
    gated = {
        Owner.AUDIENCE,
        Owner.CURRICULUM,
        Owner.OUTCOMES,
        Owner.ASSESSMENT,
        Owner.PLAN,
    }
    assert not (gated & REPAIRABLE)


def test_explicit_owner_beats_the_table():
    report = Report(quiet=True)
    report.check(False, "md", "something", owner=Owner.GLOSSARY)
    assert report.defects[0].owner is Owner.GLOSSARY


def test_bound_owner_beats_the_table():
    """`for_()` binds an owner for a run of checks, as v2's `Checker.for()` did."""
    report = Report(quiet=True)
    bound = report.for_(Owner.CURRICULUM, artefact="curriculum.yaml")
    bound.check(False, "md", "something")
    assert report.defects[0].owner is Owner.CURRICULUM
    assert report.defects[0].artefact == "curriculum.yaml"


def test_for_shares_the_defect_list_by_reference():
    """The terse one-line-per-rule style depends on this: a proxy is a view, not a copy."""
    report = Report(quiet=True)
    report.for_(Owner.QUIZ).check(False, "qz", "a")
    report.check(False, "md", "b")
    assert [d.code for d in report.defects] == ["qz", "md"]


def test_merge_folds_the_pass_count_back():
    report = Report(quiet=True)
    bound = report.for_(Owner.QUIZ)
    bound.check(True, "qz", "passes")
    assert report.passed == 0
    report.merge(bound)
    assert report.passed == 1


def test_scope_is_prefixed_onto_the_message():
    """Lesson ids are only unique within a course, so a multi-course run needs the prefix."""
    report = Report(quiet=True, scope="my-course")
    report.check(False, "md", "something [m01-l01]")
    assert report.defects[0].parity_key == "[md] my-course: something [m01-l01]"


def test_check_returns_its_boolean():
    """Rule bodies guard the next rule on the previous one's result, on one line."""
    report = Report(quiet=True)
    assert report.check(True, "md", "ok") is True
    assert report.check(False, "md", "no") is False


def test_severity_is_a_function_of_mode_not_stamped_on_the_defect():
    """The same run reports both ways without validating twice."""
    defect = Defect(code="files", message="m", transient=True)
    assert Report(strict=False).warns(defect) is True
    assert Report(strict=True).warns(defect) is False
