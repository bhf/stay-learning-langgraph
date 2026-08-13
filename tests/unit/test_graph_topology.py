"""What the graph guarantees by its shape, before any node does anything.

The point of moving sequencing out of an agent's instructions and into a graph is that
some things stop needing to be remembered. In v1 "do not plan a lesson before the
assessment exists" was a sentence in a prompt; here it is the absence of an edge. These
tests assert the properties that make that claim true, and they run without a model, a
key, or a course.
"""

from __future__ import annotations

import pytest

from stay.graph.build import build_graph
from stay.graph.state import extend

START = "__start__"
END = "__end__"


@pytest.fixture(scope="module")
def edges() -> dict[str, set[str]]:
    """Declared adjacency: plain edges plus every branch destination."""
    builder = build_graph()
    out: dict[str, set[str]] = {}
    for source, target in builder.edges:
        out.setdefault(source, set()).add(target)
    for source, branches in builder.branches.items():
        for branch in branches.values():
            for target in (branch.ends or {}).values():
                out.setdefault(source, set()).add(target)
    return out


def reachable(
    edges: dict[str, set[str]], start: str, *, without: frozenset[str] | set[str] = frozenset()
) -> set[str]:
    """Everything reachable from `start`, optionally with some nodes removed.

    Deleting a node and asking what is still reachable is how you prove a node is on
    every path rather than merely on one.
    """
    seen: set[str] = set()
    stack = [start]
    while stack:
        node = stack.pop()
        if node in seen or node in without:
            continue
        seen.add(node)
        stack.extend(edges.get(node, ()))
    return seen


def test_the_graph_compiles():
    build_graph().compile()


def test_every_node_is_reachable_from_start(edges):
    """A node nothing routes to is a stage that will never run."""
    builder = build_graph()
    assert set(builder.nodes) - reachable(edges, START) == set()


def test_every_node_can_reach_the_end(edges):
    """A node with no way out is a run that hangs after paying for it."""
    builder = build_graph()
    stuck = [
        node
        for node in builder.nodes
        if END not in reachable(edges, node)
    ]
    assert stuck == []


# --- the ordering v1 kept in a prompt ----------------------------------------


@pytest.mark.parametrize(
    ("stage", "must_pass"),
    [
        ("assessment", "outcomes"),
        ("outcomes", "curriculum"),
        ("curriculum", "audience"),
        ("audience", "scaffold"),
        # Nothing touches disk before the brief has been screened.
        ("scaffold", "moderate"),
    ],
)
def test_no_path_reaches_a_stage_without_its_predecessor(edges, stage, must_pass):
    """Remove the predecessor and the stage becomes unreachable.

    This is the property that replaces "each agent checks a status field before it
    runs". Topology cannot be skipped.
    """
    assert stage not in reachable(edges, START, without={must_pass})


def test_require_gates_is_on_every_path_into_the_wave(edges):
    """Nothing writes a lesson without passing the guard that reads both approvals.

    Note what this is *not*: it is not "every path passes the gate node". `course write`
    enters the graph at `require_gates` on purpose, running against a course whose
    gates were answered on a previous invocation -- so deleting `plan_gate_record`
    alone leaves the wave reachable, and that is correct rather than a hole.

    The guard is what closes it, and the guard checks the ledger rather than the run:
    never answered, answered no, or answered about files that have since changed. So
    the property worth asserting is that the *guard* is unavoidable.
    """
    for node in ("collect_lessons", "write_lesson", "write_capstone"):
        assert node not in reachable(edges, START, without={"require_gates"})


def test_planning_is_always_preceded_by_a_design_approval(edges):
    """The same shape one stage earlier.

    `course plan` enters at `require_design`; `course new` and `course build` arrive
    via the gate node. Between them those two are every way in, so removing both
    makes lesson planning unreachable.
    """
    assert "plan_module" not in reachable(
        edges, START, without={"require_design", "design_gate_record"}
    )


def test_a_declined_gate_cannot_reach_the_work_it_gates(edges):
    """Declining is a clean exit, not a detour.

    `declined` goes straight to END, so a run that was refused cannot fall through
    into the stage it was refused for.
    """
    assert edges["declined"] == {END}


# --- the interrupt discipline ------------------------------------------------


@pytest.mark.parametrize("gate", ["design", "plan"])
def test_each_gate_is_three_nodes_in_order(edges, gate):
    """summary -> ask -> record, and nothing else between them.

    `interrupt()` replays its whole node on resume. v2's single gate step loaded the
    course, ran every validator and suspended, so a resume re-validated; and its
    ledger write sat below the interrupt, so a resume wrote it twice. Splitting the
    three is the fix, and collapsing them again is the regression.
    """
    assert edges[f"{gate}_gate_summary"] == {f"{gate}_gate_ask"}
    assert edges[f"{gate}_gate_ask"] == {f"{gate}_gate_record"}


def test_no_interrupt_node_is_reachable_from_the_wave(edges):
    """Both gates are on the serial spine, by construction.

    Resume semantics for an interrupt inside a `Send` fan-out route by interrupt id
    and are awkward to get right. The pipeline never needs it, so the topology is what
    keeps it from happening by accident.
    """
    from_wave = reachable(edges, "collect_lessons")
    assert "design_gate_ask" not in from_wave
    assert "plan_gate_ask" not in from_wave


# --- the wave ----------------------------------------------------------------


def test_the_barrier_is_deferred(edges):
    """`gather` writes the files more than one wave node would otherwise touch.

    Without `defer=True` it runs once per arriving branch, and four agents appending
    to one run log lose each other's lines.
    """
    builder = build_graph()
    assert builder.nodes["gather"].defer is True


def test_everything_after_the_barrier_runs_once(edges):
    """The shared files are written below `gather`, never inside the wave."""
    for node in ("merge_glossary", "land_manifest", "validate"):
        assert node not in reachable(edges, "write_lesson", without={"gather"})


def test_the_glossary_is_merged_before_the_manifest_lands(edges):
    """Order matters: the manifest claims the glossary is current, so landing it first
    would be saying so before it was true."""
    assert "land_manifest" in edges["merge_glossary"]
    assert "merge_glossary" not in edges.get("land_manifest", set())


def test_the_wave_still_reaches_the_barrier_with_no_lessons(edges):
    """A course with nothing to write still has to finish rather than stop halfway."""
    assert "gather" in edges["collect_lessons"]


# --- the loops ---------------------------------------------------------------


@pytest.mark.parametrize("node", ["plan_module", "repair_round"])
def test_the_loops_are_self_loops(edges, node):
    """Visible in the compiled graph rather than hidden in a closure.

    A `for` loop inside one node would work; it would also mean a crash in module four
    loses modules one to three, and that the loop has one retry budget and one trace
    span for the whole thing.
    """
    assert node in edges[node]


def test_the_repair_loop_has_somewhere_to_stop(edges):
    assert "repair_report" in edges["repair_round"]


def test_the_recursion_limit_covers_the_worst_case():
    """The two self-loops are supersteps, and LangGraph's default is 25.

    A six-module course with two repair rounds exceeds it and dies with
    `GraphRecursionError` after the wave has already been paid for.
    """
    from stay.config import settings

    spine = 20  # intake through validate, generously
    worst_case = spine + 12 + settings.load().repair_rounds * 2
    assert settings.load().recursion_limit > worst_case


# --- the reducer -------------------------------------------------------------


def test_extend_appends():
    assert extend(["a"], ["b"]) == ["a", "b"]


def test_extend_treats_none_as_a_reset():
    """A thread is a course, so it outlives the run.

    With plain `operator.add`, a second `course write` on the same slug would inherit
    the first run's file list and re-commit files it never touched.
    """
    assert extend(["a", "b"], None) == []


def test_extend_handles_an_empty_left_side():
    assert extend(None, ["a"]) == ["a"]
