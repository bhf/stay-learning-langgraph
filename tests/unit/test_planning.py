"""The planning loop's serial accumulation, without a model.

The one thing that makes this stage serial is that each module must know what the
modules before it spent. These test that derivation, and the skip that makes a re-run
free -- both of which decide whether the loop is correct, and neither of which needs a
model to check.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from stay.graph.nodes.planning import _plans_before, plan_module
from stay.graph.routing import more_modules
from stay.store import load_course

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
    return root / SLUG


def test_the_first_module_has_nothing_to_inherit(course):
    introduced, earlier = _plans_before(load_course(SLUG), 0)
    assert introduced == []
    assert earlier == []


def test_a_later_module_inherits_every_earlier_term(course):
    """The cap is a budget being *allocated*, and this is the balance.

    Without it a module cannot know which terms are already spent, and the same term
    gets introduced twice -- which the validator would catch afterwards but which the
    course would carry until someone regenerated it.
    """
    loaded = load_course(SLUG)
    introduced, earlier = _plans_before(loaded, 1)

    first_module_terms = [
        term
        for entry in loaded.manifest.modules[0].lessons
        for term in loaded.lesson(entry.id).plan.lesson.terminology_introduced
    ]
    assert introduced == first_module_terms
    assert [e["id"] for e in earlier] == [e.id for e in loaded.manifest.modules[0].lessons]


def test_earlier_lessons_carry_what_continuity_needs(course):
    """The planner reads the earlier plans; the writer will not.

    So whatever is not in this summary the writer has to invent, which is how two
    lessons end up with two different running examples.
    """
    _, earlier = _plans_before(load_course(SLUG), 1)
    assert earlier
    for entry in earlier:
        assert set(entry) == {"id", "title", "terminology_introduced", "example_domain"}


def test_derivation_reads_disk_rather_than_state(course):
    """A module replanned by hand changes what the next module is told, for free."""
    import yaml

    loaded = load_course(SLUG)
    first = loaded.manifest.modules[0].lessons[0]
    path = course / first.plan.path

    # Edited through the parser rather than by string surgery. A hand edit that broke
    # the YAML would make the plan unloadable, `_plans_before` would skip it, and the
    # test would pass for the wrong reason -- which is exactly what happened first time.
    plan = yaml.safe_load(path.read_text(encoding="utf-8"))
    plan["lesson"]["terminology_introduced"].append("hand-added-term")
    path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")

    reloaded = load_course(SLUG)
    assert reloaded.problems == [], "the edit must leave the plan loadable"

    introduced, _ = _plans_before(reloaded, 1)
    assert "hand-added-term" in introduced


async def test_a_module_whose_plans_all_exist_is_skipped(course):
    """No model call. Asserted by the absence of one: these run with no endpoint."""
    state = await plan_module({"slug": SLUG, "module_cursor": 0})
    assert state["module_cursor"] == 1
    assert state["modules_skipped"] == 1


async def test_the_cursor_advances_past_every_module(course):
    """The loop terminates, which is the property a self-loop most needs asserting."""
    state = {"slug": SLUG, "module_cursor": 0}
    for _ in range(len(load_course(SLUG).curriculum.modules)):
        assert more_modules(state) == "more"
        state = {**state, **await plan_module(state)}
    assert more_modules(state) == "done"


async def test_a_module_is_replanned_whole_when_one_plan_is_missing(course, monkeypatch):
    """Keeping the survivors would ask the planner to allocate terminology around
    decisions it cannot revise -- which is the situation this stage exists to avoid."""
    loaded = load_course(SLUG)
    entry = loaded.manifest.modules[0].lessons[0]
    (course / entry.plan.path).unlink()

    called = False

    async def spy(**_kwargs):
        nonlocal called
        called = True
        raise RuntimeError("stop here; the point is that it was reached")

    monkeypatch.setattr("stay.graph.nodes.planning.plan_one_module", spy)
    with pytest.raises(RuntimeError):
        await plan_module({"slug": SLUG, "module_cursor": 0})
    assert called
