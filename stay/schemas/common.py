"""The base every artefact model is built on.

Why this file exists: the schemas have two audiences that pull in opposite
directions. A model is shown them as JSON Schema and writes against them, so every
field needs a `description` doing real work -- the descriptions are prompt, not
documentation. The validator and the store read them back, so they also have to be
strict enough that a malformed file is a load error rather than a surprise later.

Three decisions, each ported from `src/mastra/schemas/common.ts` with its argument:

**`Body`, no `File`.** v2 had `xxxBody` for what an agent produces and `xxxFile` for
what lands on disk, differing only by `schema_version`. The version is a property of
the serialisation, not of the artefact, so it is added by `store.files.dump_artefact`
on the way out and stripped on the way in. Callers never see it and no model has to
carry a constant field an agent might try to fill in.

**Optional means absent, not null.** v2 used zod's `nullish` throughout rather than
`nullable`, because its writer prunes nulls and a key that was never set has to read
back as one that is still not set. The equivalent here is `X | None = None` plus
`exclude_none=True` when dumping. `address_in: null` and no `address_in` must not be
two different states, because on the next read they would not be.

**No discriminated unions in anything an agent writes.** `schema.md` describes example
kinds as a union -- each kind requires its own fields and permits no other kind's --
which is exactly what a discriminated union expresses. It is modelled flat with
optional members instead, because a union of strict objects is the shape models are
least reliable at producing, and a mislabelled example is worth catching as a
repairable defect rather than as an unparseable response. The kind rules are enforced
in `stay/validate/rules.py:validate_examples`, which was going to check them anyway.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Any, Literal, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from stay import constants

# --------------------------------------------------------------------------- scalars

#: Non-empty after stripping. Whitespace is not a value, and a model asked for a
#: field it has nothing to put in will otherwise answer with a space.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
TextList = list[Text]
PositiveMinutes = Annotated[int, Field(gt=0)]

BloomLevel = Literal["remember", "understand", "apply", "analyze", "evaluate", "create"]
CognitiveLoad = Literal["low", "medium", "high"]
ExperienceLevel = Literal["beginner", "intermediate", "advanced"]
SectionType = Literal[
    "introduction",
    "motivation",
    "theory",
    "example",
    "guided_practice",
    "independent_practice",
    "reflection",
    "summary",
    "next_lesson",
]
DiagramKind = Literal[
    "flowchart", "sequence", "state", "class", "er", "timeline", "mindmap", "journey", "gitgraph"
]
ExampleKind = Literal["worked", "completion", "contrasting", "non_example", "analogy"]
AssessmentKind = Literal["question", "task", "prediction", "comparison", "scenario"]
ExerciseKind = Literal["hands_on", "analysis", "design"]
QuizKind = Literal["multiple_choice", "short_answer"]
ProbeKind = Literal["misconception", "prerequisite"]
ArtefactStatus = Literal["missing", "current", "stale"]
CourseStatus = Literal["draft", "planned", "authored"]

# The enums above are exhaustive on purpose. v1 relied on the validator to reject an
# invented value after the fact; here the schema declines to produce one, so a whole
# class of defect stops being possible rather than being caught.

# ------------------------------------------------------------------------------ ids


def _id(pattern: re.Pattern[str], shape: str) -> Any:
    """An id constrained to its shape, with the shape stated in the error.

    `must look like m01-l01` is a message a model can act on; a bare regex is not.
    """
    return Annotated[
        str,
        StringConstraints(pattern=pattern.pattern),
        Field(description=f"An id of the form {shape}"),
    ]


ModuleId = _id(constants.MODULE_ID, "m01")
LessonId = _id(constants.LESSON_ID, "m01-l01")
OutcomeId = _id(constants.OUTCOME_ID, "m01-l01-o1")
FormativeId = _id(constants.FORMATIVE_ID, "m01-l01-a1")
ExerciseId = _id(constants.EXERCISE_ID, "m01-l01-x1")
QuizItemId = _id(constants.QUIZ_ITEM_ID, "m01-l01-q1")
ExampleId = _id(constants.EXAMPLE_ID, "m01-l01-e1")
DiagnosticId = _id(constants.DIAGNOSTIC_ID, "dg1")
CheckpointId = _id(constants.CHECKPOINT_ID, "cp-m01")
MilestoneId = _id(constants.MILESTONE_ID, "pm1")
RubricId = _id(constants.RUBRIC_ID, "rc1")

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]


def _as_iso_date(value: Any) -> Any:
    """Accept what PyYAML actually hands back for an unquoted date.

    `created: 2026-08-03` is an ISO date in YAML's core schema, so `safe_load`
    resolves it to a `datetime.date` -- where v2's JS `yaml` package returned the
    string. Neither is wrong; they are different YAML versions. Coerced here rather
    than by quoting the dates on disk, because quoting them would reformat every
    course already written and the viewer reads these files too.
    """
    if isinstance(value, date):
        return value.isoformat()
    return value


IsoDate = Annotated[
    str,
    BeforeValidator(_as_iso_date),
    StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$"),
]

# ---------------------------------------------------------------------------- models


class Artefact(BaseModel):
    """The base for everything written to `courses/<slug>/`.

    `extra="forbid"` is what turns an invented field into an error instead of a
    silently discarded one -- a model that answers with `difficulty` where the schema
    says `cognitive_load` should be told, not quietly ignored.

    Reading is where that bites: a course authored by v1 or v2 could carry a field
    this schema has not learned about, and a hard load failure would take the whole
    tree down over one file. `store.course.load_course` catches it per artefact and
    records a problem, so one unreadable file is a reported defect rather than a dead
    pipeline. That is v2's `tolerate`, and it is the reason `extra="forbid"` is safe
    to have on at all.
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
        frozen=False,
    )

    def dump(self) -> dict[str, Any]:
        """The mapping that gets serialised.

        `exclude_none` is the whole reason this exists rather than callers using
        `model_dump` directly: an unset optional has to reach the disk as an absent
        key so that it reads back as unset. See the module docstring.
        """
        return self.model_dump(mode="json", exclude_none=True)


ArtefactT = TypeVar("ArtefactT", bound=Artefact)


class Note(BaseModel):
    """A place for a stage to report an upstream defect it wrote around.

    Every agent's output schema carries one. The alternative is a stage silently
    working around a mistake it noticed, which converts a repairable defect in one
    artefact into an unexplained oddity in the next.
    """

    notes: Text | None = Field(
        default=None,
        description=(
            "Anything you had to work around, or the decision here you are least "
            "certain of. Leave unset if there is nothing to report."
        ),
    )
