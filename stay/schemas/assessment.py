"""`assessment.yaml` -- what would prove each outcome. Upstream: outcomes.yaml.

Written *before* any lesson is planned, and the order is the point. You decide what
evidence would prove an outcome, then the lesson is built to produce that evidence. A
quiz derived from finished prose can only test what the prose happened to cover, so
the two agree by construction and the quiz can never reveal that the lesson missed.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from stay.schemas.common import (
    Artefact,
    AssessmentKind,
    BloomLevel,
    CheckpointId,
    DiagnosticId,
    FormativeId,
    ModuleId,
    OutcomeId,
    ProbeKind,
    Text,
)


class DiagnosticItem(Artefact):
    """Run before the course, to find out which wrong models are actually present."""

    id: DiagnosticId
    prompt: Text = Field(description="The item as the learner sees it")
    probes: ProbeKind
    target: Text = Field(
        description=(
            "Quotes a misconception or an assumed prerequisite from audience.yaml, verbatim"
        )
    )
    reveals: Text = Field(description="What a wrong answer tells you, and what it changes")


class FormativeItem(Artefact):
    id: FormativeId
    assesses: OutcomeId
    bloom: BloomLevel = Field(description="Must not exceed the assessed outcome's level")
    kind: AssessmentKind
    prompt: Text = Field(
        description="The item as the learner sees it. Do not write the answer into the prompt."
    )
    success_criteria: Text = Field(
        description=(
            "What a correct response contains, so a second person could mark it the same "
            "way. Not that it must be correct -- what it must contain."
        )
    )


class Checkpoint(Artefact):
    """One per module, placed after it. Assesses across the module's lessons."""

    id: CheckpointId
    after: ModuleId
    assesses: list[OutcomeId] = Field(min_length=1)
    prompt: Text
    success_criteria: Text


class Summative(Artefact):
    id: Literal["sm"] = "sm"
    assesses: list[OutcomeId] = Field(
        min_length=1, description="At least one outcome from every module"
    )
    prompt: Text
    success_criteria: Text


class Diagnostic(Artefact):
    items: list[DiagnosticItem] = Field(min_length=1)


class Assessment(Artefact):
    diagnostic: Diagnostic
    formative: list[FormativeItem] = Field(
        min_length=1, description="Every outcome gets at least one item"
    )
    checkpoints: list[Checkpoint] = Field(
        min_length=1, description="Exactly one per module, placed after it"
    )
    summative: Summative
