"""The contract: this port agrees with v1, defect for defect.

Four tiers, in increasing order of how much they let through:

- **Tier 0** pins the reference. Every other tier compares against numbers a person
  measured, so those numbers have to be asserted rather than remembered.
- **Tier 1** is the contract itself: the same defects, no extras, no omissions, in
  both severity modes.
- **Tier 2** catches the failure Tier 1 structurally cannot see -- a rule that stopped
  running. A check that never executes also never fails, so a whole validator function
  could be dropped and Tier 1 would go green.
- **Tier 3** is ordering, and is informational. Reordering modules changes it and that
  is fine.
"""

from __future__ import annotations

from collections import Counter

import pytest

from stay.validate import validate_course

from .conftest import (
    FIXTURE,
    KNOWN_V1_BUGS,
    V1_FAILURES,
    V1_PASSED,
    V1_WARNINGS,
)

MODES = [
    pytest.param(False, id="default"),
    pytest.param(True, id="strict"),
]


def _diff(want: Counter[str], got: Counter[str]) -> str:
    missing = want - got
    extra = got - want
    lines: list[str] = []
    if missing:
        lines.append("MISSING (v1 reports these, the port does not):")
        lines += [f"    {key}  x{n}" for key, n in sorted(missing.items())]
    if extra:
        lines.append("EXTRA (the port reports these, v1 does not):")
        lines += [f"    {key}  x{n}" for key, n in sorted(extra.items())]
    return "\n" + "\n".join(lines)


# --- Tier 0: the reference has not moved ------------------------------------------


@pytest.mark.parametrize("strict", MODES)
def test_reference_baseline_has_not_moved(reference_run, strict):
    """The fixture is fully generated, so no check is transient and --strict is a no-op.

    That makes it a stable anchor in both modes, and also means it cannot exercise the
    WARN path at all -- which is what `test_partial_parity.py` is for.
    """
    report = reference_run(strict)
    assert len(report.failures) == V1_FAILURES
    assert len(report.warnings) == V1_WARNINGS
    assert report.passed == V1_PASSED


def test_known_bugs_are_actually_reported_by_v1(reference_run):
    """The exemption list describes v1, not our wishes about it.

    If a key here stops appearing in v1's output, the exemption is stale and Tier 1
    would silently start accepting a real omission.
    """
    failures = set(reference_run(False).failures)
    assert failures >= KNOWN_V1_BUGS, KNOWN_V1_BUGS - failures


# --- Tier 1: the contract ---------------------------------------------------------


@pytest.mark.parametrize("strict", MODES)
def test_defect_multiset_matches(reference_run, in_workspace, strict):
    """Every defect v1 finds, this port finds -- minus the five sanctioned ones.

    A multiset rather than a set: the same message can legitimately arise twice from
    two different files, and collapsing duplicates would hide one of them going missing.
    """
    expected = reference_run(strict)
    actual = validate_course(in_workspace / FIXTURE, strict=strict)

    want_fail = Counter(k for k in expected.failures if k not in KNOWN_V1_BUGS)
    got_fail = Counter(d.parity_key for d in actual.failures())
    assert got_fail == want_fail, _diff(want_fail, got_fail)

    want_warn = Counter(k for k in expected.warnings if k not in KNOWN_V1_BUGS)
    got_warn = Counter(d.parity_key for d in actual.warnings())
    assert got_warn == want_warn, _diff(want_warn, got_warn)


def test_sanctioned_divergence_is_exactly_the_glossary_sort(reference_run, in_workspace):
    """State the divergence as a measurement, not as a subtraction.

    Tier 1 proves the port omits nothing *except* these. This proves it omits *all* of
    them -- i.e. the casefold fix is actually in effect. Together the two bound the
    divergence from both sides, so it can neither grow nor quietly disappear.
    """
    expected = set(reference_run(False).failures)
    actual = {d.parity_key for d in validate_course(in_workspace / FIXTURE).failures()}
    assert expected - actual == KNOWN_V1_BUGS


# --- Tier 2: nothing was silently skipped -----------------------------------------


@pytest.mark.parametrize("strict", MODES)
def test_pass_count_matches(reference_run, in_workspace, strict):
    """A rule that never runs also never fails, and Tier 1 cannot see that.

    The five sanctioned defects become five *passes*, so the port's tally is v1's plus
    exactly that many. Any other drift -- a dropped function, a check made conditional,
    a loop that stops early -- moves this number and nothing else would notice.
    """
    expected = reference_run(strict)
    actual = validate_course(in_workspace / FIXTURE, strict=strict)
    assert actual.passed == expected.passed + len(KNOWN_V1_BUGS)


@pytest.mark.parametrize("strict", MODES)
def test_total_checks_match(reference_run, in_workspace, strict):
    """Passes plus defects: the same rules ran, whatever their verdicts."""
    expected = reference_run(strict)
    actual = validate_course(in_workspace / FIXTURE, strict=strict)
    assert actual.passed + len(actual.defects) == expected.passed + len(expected.failures) + len(
        expected.warnings
    )


# --- Tier 3: informational --------------------------------------------------------


@pytest.mark.xfail(reason="ordering is not part of the contract", strict=False)
def test_defect_order_matches(reference_run, in_workspace):
    expected = [k for k in reference_run(False).failures if k not in KNOWN_V1_BUGS]
    actual = [d.parity_key for d in validate_course(in_workspace / FIXTURE).failures()]
    assert actual == expected


# --- the port's own guarantees, which v1 has no equivalent of ---------------------


def test_every_defect_has_an_owner(in_workspace):
    """v2 declared `owner` and then routed on file paths, so the field was decorative.

    Here the repair loop dispatches on it, so an unowned defect is a defect that cannot
    be handed to anybody.
    """
    from stay.validate import Owner

    for defect in validate_course(in_workspace / FIXTURE).defects:
        assert isinstance(defect.owner, Owner)


def test_repairable_defects_route_to_the_stage_that_wrote_the_file(in_workspace):
    """The four repairable owners are the ones routing has consequences for.

    On this fixture that means the prose defects go to the lesson writer and the rubric
    defect goes to the capstone designer -- not to `pipeline`, which would strand them.
    """
    from stay.validate import Owner

    by_code = {d.code: d.owner for d in validate_course(in_workspace / FIXTURE).failures()}
    assert by_code["md"] is Owner.CONTENT
    assert by_code["prj"] is Owner.PROJECT


def test_library_api_does_not_print(in_workspace, capsys):
    """A validator called from inside a graph superstep must not write to stdout.

    v1 printed as it checked because its output *was* its return value. This one is
    called by a node that has 1500 checks' worth of nothing useful to say.
    """
    validate_course(in_workspace / FIXTURE)
    assert capsys.readouterr().out == ""
