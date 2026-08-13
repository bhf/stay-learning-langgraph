"""`outcomes.yaml` -- what the learner can do afterwards. Upstream: curriculum.yaml.

Three to five per lesson. Each opens with exactly one observable verb drawn from
`data/bloom-verbs.yaml`, which the validator checks against the same file the outcomes
designer is shown.
"""

from __future__ import annotations

from pydantic import Field

from stay.constants import MAX_OUTCOMES_PER_LESSON, MIN_OUTCOMES_PER_LESSON
from stay.schemas.common import Artefact, BloomLevel, LessonId, OutcomeId, Text


class Outcome(Artefact):
    id: OutcomeId
    statement: Text = Field(
        description=(
            "Starts with exactly one observable verb and describes learner behaviour. "
            "'Understand', 'know' and 'appreciate' are banned: nobody can watch them happen."
        )
    )
    bloom: BloomLevel = Field(description="Must match the statement's verb")
    evidence: Text = Field(
        description=(
            "How the outcome would be observed. The assessment designer builds directly "
            "from this, so write what the learner would produce, not that they would succeed."
        )
    )


class OutcomesLesson(Artefact):
    id: LessonId
    outcomes: list[Outcome] = Field(
        min_length=MIN_OUTCOMES_PER_LESSON, max_length=MAX_OUTCOMES_PER_LESSON
    )


class Outcomes(Artefact):
    lessons: list[OutcomesLesson] = Field(min_length=1)
