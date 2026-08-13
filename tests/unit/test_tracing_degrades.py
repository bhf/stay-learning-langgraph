"""Tracing must never be able to break a run.

A course-authoring run that fails because the observability stack is down has traded a
diagnostic for an outage. These tests cover the four independent ways that is prevented,
and they run in CI in both configurations -- explicitly disabled, and configured against
a server that is not there. Those are different code paths.
"""

from __future__ import annotations

import pytest

from stay.observability import scores, tracing
from stay.validate import Report


@pytest.fixture(autouse=True)
def _fresh_verdict():
    """`enabled()` is cached, so each case has to start from nothing."""
    tracing.reset()
    yield
    tracing.reset()


@pytest.fixture
def no_langfuse(monkeypatch):
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("LANGFUSE_TRACING_ENABLED", raising=False)


# --- layer 1: switched off ----------------------------------------------------


def test_the_switch_turns_everything_off(monkeypatch, no_langfuse):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-x")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-x")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    assert tracing.enabled() is False


# --- layer 2: not configured (a fresh clone) ---------------------------------


def test_missing_keys_short_circuit_before_any_network_call(no_langfuse):
    """The default state of a fresh clone.

    A new contributor gets a working pipeline before they get a working Langfuse, and
    without paying a connection timeout to find that out.
    """
    assert tracing.enabled() is False


# --- layer 3: configured but unreachable -------------------------------------


def test_an_unreachable_server_turns_tracing_off_rather_than_failing(monkeypatch, no_langfuse):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-nope")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-nope")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:1")  # nothing listens
    assert tracing.enabled() is False


def test_the_verdict_is_cached_so_a_dead_stack_costs_one_timeout(monkeypatch, no_langfuse):
    """Not one per node. A wave of twelve calls should not pay twelve timeouts."""
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-nope")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-nope")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:1")

    calls = 0
    import langfuse

    original = langfuse.get_client

    def counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(langfuse, "get_client", counting)
    for _ in range(5):
        tracing.enabled()
    assert calls <= 1


# --- layer 4: the call sites tolerate anything -------------------------------


def test_callbacks_is_an_empty_list_rather_than_none(no_langfuse):
    """The trick the whole design rests on.

    `config={"callbacks": []}` is valid LangGraph, so there is no `if tracing:` branch
    anywhere in the graph code -- which is what stops the degradation path rotting
    untested. It is the same path.
    """
    assert tracing.callbacks("abc") == []


def test_no_trace_id_without_a_server(no_langfuse):
    assert tracing.new_trace_id("some-course") is None


def test_the_run_context_is_transparent_when_off(no_langfuse):
    entered = False
    with tracing.run_context("some-course", "write"):
        entered = True
    assert entered


def test_flush_and_shutdown_are_safe_when_off(no_langfuse):
    tracing.flush()
    tracing.shutdown()


def test_pushing_scores_without_a_server_does_nothing_and_raises_nothing(no_langfuse):
    report = Report(quiet=True)
    report.check(False, "md", "a defect")
    scores.push_validation_scores(report, trace_id="abc", slug="x")
    scores.push_validation_scores(report, trace_id=None, slug="x")
    scores.push_run_scores({"written": ["a"], "round": 1}, trace_id="abc")


def test_a_trace_id_of_none_is_tolerated_everywhere(no_langfuse):
    """`new_trace_id` returns None when off, and every consumer has to accept that."""
    assert tracing.callbacks(None) == []
    scores.push_run_scores({}, trace_id=None)


# --- the scores themselves ----------------------------------------------------


def test_every_owner_is_scored_including_the_clean_ones():
    """A missing score reads as "not measured"; a zero reads as "measured, and clean".

    Only the second is true, and a gap in a chart is ambiguous in a way a zero is not.
    """
    from stay.validate import Owner, group_by_owner

    report = Report(quiet=True)
    report.check(False, "md", "one prose defect")
    grouped = group_by_owner(report.failures())

    assert set(grouped) == set(Owner)
    assert len(grouped[Owner.CONTENT]) == 1
    assert grouped[Owner.QUIZ] == []
