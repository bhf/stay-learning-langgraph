"""Validator defect counts, pushed as scores on every run.

This is the payload. Everything in `tracing.py` is plumbing to make it line up.

An LLM scorer gives an opinion that costs money and moves between runs. The validator
gives a count that costs nothing and is reproducible to the defect. Attaching it to the
trace turns Langfuse into a regression dashboard for the **authoring method** rather
than for any one course: the question that matters is whether tomorrow's run of the same
course produces fewer defects than today's, and that is only answerable if the number is
on the trace.

Every owner gets a score, **including the ones with nothing wrong.** A missing score
reads as "not measured"; a zero reads as "measured, and clean". Only the second is true,
and the difference is what makes a chart of them legible -- a gap in a series is
ambiguous in a way a zero is not.
"""

from __future__ import annotations

import contextlib
import logging

from stay.observability.tracing import enabled
from stay.validate import Owner, Report, group_by_owner

log = logging.getLogger(__name__)


def push_validation_scores(report: Report, *, trace_id: str | None, slug: str) -> None:
    """One overall count, one pass/fail, and one per owner.

    Wrapped in `suppress` throughout: this runs after the course is already written, so
    a failure here has nothing left to protect. Losing a metric is not worth losing a
    run that succeeded.
    """
    if not enabled() or not trace_id:
        return

    with contextlib.suppress(Exception):
        from langfuse import get_client

        client = get_client()
        failures = report.failures()
        warnings = report.warnings()

        client.create_score(
            name="validator_defects",
            value=float(len(failures)),
            trace_id=trace_id,
            data_type="NUMERIC",
            comment=f"{len(failures)} failures, {len(warnings)} warnings in {slug}",
        )
        client.create_score(
            name="validator_passed",
            value=1.0 if not failures else 0.0,
            trace_id=trace_id,
            data_type="BOOLEAN",
        )
        # The pass count is the one that catches a *silently weaker* validator: a rule
        # that stops running also stops failing, and `validator_defects` would improve.
        client.create_score(
            name="validator_checks_run",
            value=float(report.passed + len(report.defects)),
            trace_id=trace_id,
            data_type="NUMERIC",
        )

        grouped = group_by_owner(failures)
        for owner in Owner:
            client.create_score(
                name=f"defects.{owner.value}",
                value=float(len(grouped[owner])),
                trace_id=trace_id,
                data_type="NUMERIC",
            )

        client.flush()


def push_run_scores(state: dict, *, trace_id: str | None) -> None:
    """What the run itself did, as distinct from what the course came out like.

    Separate from the validator scores because they answer different questions. These
    say how much work happened; those say how good it was. A run that rewrote nothing
    and a run that rewrote everything can both end clean.
    """
    if not enabled() or not trace_id:
        return

    with contextlib.suppress(Exception):
        from langfuse import get_client

        client = get_client()
        for name, value in [
            ("run.files_written", len(state.get("written") or [])),
            ("run.modules_planned", state.get("modules_planned", 0)),
            ("run.repair_rounds", state.get("round", 0)),
            ("run.files_rewritten", len(state.get("rewritten") or [])),
            ("run.upstream_notes", len(state.get("notes") or [])),
        ]:
            client.create_score(
                name=name, value=float(value), trace_id=trace_id, data_type="NUMERIC"
            )
        client.flush()
