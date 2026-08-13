"""The repair loop's stopping conditions and its routing.

Both are pure functions of state and a defect list, which is deliberate: a loop that
decides when to stop by consulting a model is a loop with no bound. These tests need
neither a model nor a course.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from stay.graph.nodes.repair import _actionable, _as_instruction, _route
from stay.graph.routing import repair_again
from stay.store import load_course
from stay.validate import REPAIRABLE, Defect, Owner

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "parity"
    / "workspace"
    / "courses"
    / "how-http-requests-travel"
)
SLUG = "how-http-requests-travel"


@pytest.fixture
def course(tmp_path, monkeypatch):
    root = tmp_path / "courses"
    shutil.copytree(SOURCE, root / SLUG)
    monkeypatch.setenv("COURSES_DIR", str(root))
    return load_course(SLUG)


# --- what may be repaired at all ---------------------------------------------


def test_only_leaf_artefacts_are_actionable():
    """Everything upstream was approved at a gate.

    Silently editing an approved artefact turns the approval into a signature on a
    document that has since changed, so those defects are reported and left.
    """
    defects = [Defect(code=c, message="m", owner=o) for c, o in [
        ("md", Owner.CONTENT),
        ("qz", Owner.QUIZ),
        ("prj", Owner.PROJECT),
        ("ex", Owner.EXERCISES),
        ("cur", Owner.CURRICULUM),
        ("aud", Owner.AUDIENCE),
        ("sec", Owner.PLAN),
        ("files", Owner.PIPELINE),
    ]]
    assert {d.owner for d in _actionable(defects)} == REPAIRABLE


def test_a_course_with_only_gated_defects_has_nothing_to_hand_back():
    defects = [Defect(code="cur", message="m", owner=Owner.CURRICULUM)]
    assert _actionable(defects) == []


# --- routing ------------------------------------------------------------------


def test_a_defect_is_routed_to_the_lesson_it_names(course):
    lesson = course.lessons[0].id
    defect = Defect(code="md", message=f"longest sentence 42 words <= 30 [{lesson}]",
                    owner=Owner.CONTENT)
    assert _route(course, [defect]) == {(lesson, Owner.CONTENT): [defect]}


def test_defects_for_one_lesson_and_owner_are_handed_over_together(course):
    """One call per (lesson, stage), not one per defect.

    A stage asked to fix two things at once fixes both in one rewrite; asked twice, the
    second rewrite discards the first.
    """
    lesson = course.lessons[0].id
    defects = [
        Defect(code="md", message=f"one thing [{lesson}]", owner=Owner.CONTENT),
        Defect(code="md", message=f"another [{lesson}]", owner=Owner.CONTENT),
    ]
    routed = _route(course, defects)
    assert list(routed) == [(lesson, Owner.CONTENT)]
    assert len(routed[(lesson, Owner.CONTENT)]) == 2


def test_the_same_lesson_can_be_routed_to_two_stages(course):
    """Prose and quiz are different prompts and different files."""
    lesson = course.lessons[0].id
    routed = _route(course, [
        Defect(code="md", message=f"prose [{lesson}]", owner=Owner.CONTENT),
        Defect(code="qz", message=f"quiz [{lesson}]", owner=Owner.QUIZ),
    ])
    assert set(routed) == {(lesson, Owner.CONTENT), (lesson, Owner.QUIZ)}


def test_a_capstone_defect_needs_no_lesson(course):
    """The capstone is one file for the whole course."""
    defect = Defect(code="prj", message="levels describe the work [rc1]", owner=Owner.PROJECT)
    assert _route(course, [defect]) == {("", Owner.PROJECT): [defect]}


def test_a_lesson_defect_naming_no_lesson_is_dropped(course):
    """It cannot be handed to a lesson stage, so it is reported rather than guessed at."""
    assert _route(course, [Defect(code="md", message="no id here", owner=Owner.CONTENT)]) == {}


def test_gated_defects_are_never_routed(course):
    assert _route(course, [
        Defect(code="cur", message=f"x [{course.lessons[0].id}]", owner=Owner.CURRICULUM),
    ]) == {}


# --- retrieval defects, which name a term rather than a lesson ----------------


def test_a_retrieval_defect_is_routed_via_the_glossary(course):
    """Neither predecessor could fix these.

    The message names a term and no lesson, so path matching has nothing to match on.
    But `first_used` says exactly which lesson introduced it, and the fix -- a quiz
    item -- is a repairable leaf. That makes the lookup safe rather than a guess.
    """
    term = course.glossary.terms[0]
    defect = Defect(
        code="ret",
        message=f"'{term.term}' is asked for in an exercise or a quiz",
        owner=Owner.QUIZ,
    )
    assert _route(course, [defect]) == {(term.first_used, Owner.QUIZ): [defect]}


def test_a_retrieval_defect_for_an_unknown_term_is_dropped(course):
    """A term the glossary has never heard of cannot be handed anywhere."""
    defect = Defect(code="ret", message="'not-a-real-term' is asked for", owner=Owner.QUIZ)
    assert _route(course, [defect]) == {}


def test_spacing_defects_stay_unrepairable(course):
    """The asymmetry is deliberate.

    `spc` says a term is never met *again*, so the fix lands in some later lesson --
    which one is a judgement about pacing, not a lookup, and guessing would have the
    loop rewriting a lesson nobody complained about.
    """
    term = course.glossary.terms[0]
    defect = Defect(
        code="spc", message=f"'{term.term}' is met again after m01-l01", owner=Owner.GLOSSARY
    )
    assert _route(course, [defect]) == {}


def test_a_retrieval_defect_is_rephrased_as_an_instruction():
    """The validator states the condition that should hold; a repair prompt needs the
    opposite. Handed the raw message, a model reasonably concludes it is already done."""
    defect = Defect(
        code="ret", message="'cache expiry' is asked for in an exercise or a quiz",
        owner=Owner.QUIZ,
    )
    instruction = _as_instruction(defect)
    assert "cache expiry" in instruction
    assert "no quiz item" in instruction


def test_other_defects_are_passed_through_verbatim():
    """Only `ret` reads backwards. Rewriting the rest would drift from the validator."""
    defect = Defect(code="md", message="longest sentence 42 words <= 30 [m01-l01]")
    assert _as_instruction(defect) == defect.message


# --- when the loop stops ------------------------------------------------------


def test_it_stops_when_nothing_is_left():
    state = {"remaining": 0, "actionable": 0, "progressing": True, "round": 1}
    assert repair_again(state) == "done"


def test_it_stops_when_nothing_left_is_fixable():
    """Defects upstream of the gates survive, and no number of rounds changes that."""
    state = {"remaining": 5, "actionable": 0, "progressing": True, "round": 1}
    assert repair_again(state) == "done"


def test_it_stops_when_a_round_fixed_nothing():
    """The condition that matters most.

    A model asked twice for the same correction usually returns the same text, so
    without this the loop spends its whole budget confirming a stalemate.
    """
    state = {"remaining": 5, "actionable": 3, "progressing": False, "round": 1}
    assert repair_again(state) == "done"


def test_it_stops_at_the_round_cap(monkeypatch):
    monkeypatch.setenv("STAY_REPAIR_ROUNDS", "2")
    state = {"remaining": 5, "actionable": 3, "progressing": True, "round": 2}
    assert repair_again(state) == "done"


def test_it_continues_while_it_is_still_helping(monkeypatch):
    monkeypatch.setenv("STAY_REPAIR_ROUNDS", "2")
    state = {
        "remaining": 5, "actionable": 3, "progressing": True, "round": 1,
    }
    assert repair_again(state) == "again"


def test_the_cap_is_configurable(monkeypatch):
    state = {"remaining": 5, "actionable": 3, "progressing": True, "round": 4}
    monkeypatch.setenv("STAY_REPAIR_ROUNDS", "2")
    assert repair_again(state) == "done"
    monkeypatch.setenv("STAY_REPAIR_ROUNDS", "6")
    assert repair_again(state) == "again"
