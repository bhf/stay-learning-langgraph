"""The design spine's behaviour that does not need a model.

Everything here is about *not* calling one: which stages skip, when a gate declines to
ask again, and what happens to an approval when the thing it approved changes. Those
are the properties that decide whether re-running a command is cheap or expensive, and
they are exactly the ones an end-to-end run is too slow to check every time.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from stay import store
from stay.graph.nodes import design, gates

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "parity"
    / "workspace"
    / "courses"
    / "how-http-requests-travel"
)
SLUG = "how-http-requests-travel"
WHEN = "2026-08-13"


@pytest.fixture
def course(tmp_path, monkeypatch):
    root = tmp_path / "courses"
    shutil.copytree(SOURCE, root / SLUG)
    monkeypatch.setenv("COURSES_DIR", str(root))
    return root / SLUG


# --- intake ------------------------------------------------------------------


async def test_intake_reports_what_cannot_be_inferred():
    state = await design.intake({"brief": {"topic": "x"}})
    assert set(state["missing"]) == {"audience", "experience", "time_available"}


async def test_intake_recomputes_rather_than_assuming_an_answer_was_complete():
    """A person may reply to two of three questions, and the third still has to be asked."""
    state = await design.intake({"brief": {"topic": "x", "audience": "y"}})
    assert set(state["missing"]) == {"experience", "time_available"}


async def test_a_complete_brief_asks_nothing():
    brief = {
        "topic": "x",
        "audience": "y",
        "experience": "beginner",
        "time_available": "90 minutes",
    }
    assert (await design.intake({"brief": brief}))["missing"] == []


# --- idempotency: the reason a re-run is cheap -------------------------------


async def test_moderation_is_skipped_once_the_course_exists(course, monkeypatch):
    """The screen guards the first write. If the directory is there, it already ran.

    Without this, every re-run of `course new` spends a model call reaching the same
    conclusion about the same words.
    """
    called = False

    async def spy(*_args, **_kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr("stay.guardrails.moderation.screen_brief", spy)
    await design.moderate({"slug": SLUG, "brief": {"topic": "x"}})
    assert called is False


async def test_scaffold_does_not_overwrite_an_existing_manifest(course):
    before = (course / "course.yaml").read_bytes()
    await design.scaffold({"slug": SLUG, "brief": {"topic": "x"}})
    assert (course / "course.yaml").read_bytes() == before


@pytest.mark.parametrize(
    "node", [design.audience, design.curriculum, design.outcomes, design.assessment]
)
async def test_each_design_stage_skips_when_its_artefact_exists(course, node):
    """No model, no write. A stage whose file is on disk has nothing to decide.

    Asserted by the absence of a model: these tests run with no key and no endpoint, so
    a stage that did not skip would raise rather than quietly cost money.
    """
    await node({"slug": SLUG, "brief": {}})


# --- gates -------------------------------------------------------------------


@pytest.fixture
def gate_graph():
    """The three design-gate nodes, compiled with a checkpointer.

    `interrupt()` cannot be called outside a runnable context -- it needs the graph's
    config to know which checkpoint to suspend into -- so these run through a real
    compiled graph rather than by calling the node. That is the more faithful test
    anyway: it exercises the suspend, the snapshot and the resume, which is what a
    person actually meets.
    """
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph

    from stay.graph.state import CourseState

    builder = StateGraph(CourseState)
    builder.add_node("summary", gates.design_gate_summary)
    builder.add_node("ask", gates.design_gate_ask)
    builder.add_node("record", gates.design_gate_record)
    builder.add_edge(START, "summary")
    builder.add_edge("summary", "ask")
    builder.add_edge("ask", "record")
    builder.add_edge("record", END)
    return builder.compile(checkpointer=InMemorySaver())


async def test_an_unanswered_gate_suspends_the_run(course, gate_graph):
    config = {"configurable": {"thread_id": SLUG}}
    await gate_graph.ainvoke({"slug": SLUG}, config=config)

    snapshot = await gate_graph.aget_state(config)
    assert snapshot.interrupts, "the run should be waiting for an answer"
    assert snapshot.interrupts[0].value["gate"] == "design"


async def test_resuming_records_the_answer(course, gate_graph):
    """The whole round trip: suspend, answer, sign the approval against the files."""
    from langgraph.types import Command

    config = {"configurable": {"thread_id": SLUG}}
    await gate_graph.ainvoke({"slug": SLUG}, config=config)
    await gate_graph.ainvoke(
        Command(resume={"approved": True, "comment": "looks right"}), config=config
    )

    recorded = store.read_gates(SLUG)["design"]
    assert recorded.approved is True
    assert recorded.comment == "looks right"
    assert set(recorded.covered or {}) == set(store.covered_by(store.read_manifest(SLUG), "design"))


async def test_the_summary_is_computed_above_the_interrupt(course, gate_graph):
    """So a person who takes a day to answer does not pay for the validation twice.

    Asserted by the summary being in state *before* the answer arrives: if it were
    computed in the asking node it would not survive the suspend.
    """
    config = {"configurable": {"thread_id": SLUG}}
    await gate_graph.ainvoke({"slug": SLUG}, config=config)
    snapshot = await gate_graph.aget_state(config)
    assert "modules" in snapshot.values["gate_summary"]["summary"]


async def test_an_approval_about_unchanged_bytes_is_not_asked_again(course):
    """Asking again is how a gate stops being read and starts being clicked through."""
    store.record_gate(SLUG, store.read_manifest(SLUG), "design", approved=True, when=WHEN)
    state = {"slug": SLUG, "gate_summary": {"gate": "design", "summary": "s", "defects": []}}
    decision = (await gates.design_gate_ask(state))["gate_decision"]
    assert decision["approved"] is True
    assert decision["reaffirmed"] is True


async def test_an_approval_asks_again_once_a_covered_file_moves(course, gate_graph):
    """The case the whole ledger exists for.

    Approving a curriculum and then editing it must not leave the approval behind to
    wave the edit through -- so the run suspends again rather than sailing past.
    """
    store.record_gate(SLUG, store.read_manifest(SLUG), "design", approved=True, when=WHEN)
    path = course / "curriculum.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")

    config = {"configurable": {"thread_id": SLUG}}
    await gate_graph.ainvoke({"slug": SLUG}, config=config)
    assert (await gate_graph.aget_state(config)).interrupts


async def test_an_untouched_approval_does_not_suspend(course, gate_graph):
    """The other half of the same property: a re-run of an approved course is free."""
    store.record_gate(SLUG, store.read_manifest(SLUG), "design", approved=True, when=WHEN)
    config = {"configurable": {"thread_id": SLUG}}
    await gate_graph.ainvoke({"slug": SLUG}, config=config)
    assert not (await gate_graph.aget_state(config)).interrupts


async def test_auto_approve_answers_the_gate_rather_than_skipping_it(course):
    """`--yes` is a decision, and it is recorded with the same hashes a person's would be."""
    state = {
        "slug": SLUG,
        "auto_approve": True,
        "gate_summary": {"gate": "design", "summary": "s", "defects": []},
    }
    decision = (await gates.design_gate_ask(state))["gate_decision"]
    assert decision["approved"] is True
    assert "auto-approved" in decision["comment"]

    await gates.design_gate_record({**state, "gate_decision": decision})
    recorded = store.read_gates(SLUG)["design"]
    assert recorded.approved is True
    assert recorded.covered  # signed against the files, not merely asserted


async def test_a_reaffirmation_does_not_restamp_the_ledger(course):
    """Rewriting `at` would make an approval look fresher than the moment it was given."""
    store.record_gate(
        SLUG, store.read_manifest(SLUG), "design", approved=True, when="2020-01-01"
    )
    state = {
        "slug": SLUG,
        "gate_summary": {"gate": "design", "summary": "s", "defects": []},
        "gate_decision": {"approved": True, "reaffirmed": True},
    }
    await gates.design_gate_record(state)
    assert store.read_gates(SLUG)["design"].at == "2020-01-01"


async def test_a_declined_gate_is_recorded_as_declined(course):
    state = {
        "slug": SLUG,
        "gate_summary": {"gate": "design", "summary": "s", "defects": []},
        "gate_decision": {"approved": False, "comment": "wrong audience"},
    }
    await gates.design_gate_record(state)
    recorded = store.read_gates(SLUG)["design"]
    assert recorded.approved is False
    assert recorded.comment == "wrong audience"


# --- guards ------------------------------------------------------------------


async def test_the_guard_blocks_when_no_gate_was_answered(course):
    assert (await gates.require_design({"slug": SLUG}))["blocked"]


async def test_the_guard_passes_once_the_gate_is_met(course):
    store.record_gate(SLUG, store.read_manifest(SLUG), "design", approved=True, when=WHEN)
    assert (await gates.require_design({"slug": SLUG}))["blocked"] is None


async def test_the_wave_guard_needs_both_gates(course):
    manifest = store.read_manifest(SLUG)
    store.record_gate(SLUG, manifest, "design", approved=True, when=WHEN)
    blocked = (await gates.require_gates({"slug": SLUG}))["blocked"]
    assert blocked and "plan gate" in blocked

    store.record_gate(SLUG, manifest, "plan", approved=True, when=WHEN)
    assert (await gates.require_gates({"slug": SLUG}))["blocked"] is None


async def test_declining_reports_the_reason_rather_than_raising(course):
    """A person saying no is not a crash."""
    state = await gates.declined({"slug": SLUG, "blocked": "the design gate was declined"})
    assert state["verdict"] == "the design gate was declined"
