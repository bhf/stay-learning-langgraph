"""`<lesson>.plan.yaml` -- the shape of one lesson. Upstream: assessment.yaml.

The richest artefact in the pipeline, and the last one written serially. Everything
after it runs concurrently, which is what `continuity` is for: it records what the
writer would otherwise have had to read the previous lesson's prose to learn, and its
absence is what forces a lesson to be written in sequence instead.
"""

from __future__ import annotations

from pydantic import Field

from stay.constants import (
    LOAD_BANDS,
    MAX_DIAGRAM_NODES,
    MIN_CONTRASTING_CASES,
    MIN_EXAMPLE_STEPS,
    OUTCOME_EXEMPT,
    SECTION_ORDER,
)
from stay.schemas.common import (
    Artefact,
    DiagramKind,
    ExampleId,
    ExampleKind,
    LessonId,
    OutcomeId,
    PositiveMinutes,
    SectionType,
    Text,
    TextList,
)


class Example(Artefact):
    """One worked illustration.

    `schema.md` states each kind requires its own fields and permits no other kind's,
    which is naturally a discriminated union. It is modelled flat with optional members
    instead, because a union of strict objects is the shape models are least reliable
    at producing, and a *mislabelled* example is worth catching as a repairable defect
    rather than as an unparseable response.

    The kind rules are enforced in `stay/validate/rules.py:validate_examples`, against
    `constants.EXAMPLE_FIELDS`, which was going to check them regardless.
    """

    id: ExampleId
    kind: ExampleKind
    title: Text = Field(
        description="Becomes an ### heading in the prose. No angle-bracket placeholders."
    )
    demonstrates: Text = Field(description="The one thing the reader takes from it")
    covers_outcomes: list[OutcomeId] = Field(
        min_length=1, description="A non-empty subset of the section's outcomes"
    )

    steps: TextList | None = Field(
        default=None,
        description=(
            f"worked, completion: at least {MIN_EXAMPLE_STEPS}. Labels, not prose -- "
            "fewer than that is a definition with a colon."
        ),
    )
    learner_completes: Text | None = Field(
        default=None, description="completion: what the learner finishes"
    )
    cases: TextList | None = Field(
        default=None,
        description=f"contrasting: at least {MIN_CONTRASTING_CASES}. Labels, not prose.",
    )
    varies: Text | None = Field(
        default=None, description="contrasting: the single dimension the cases differ on"
    )
    why_not: Text | None = Field(
        default=None,
        description="non_example: why it does not qualify despite looking like it does",
    )
    maps_to: Text | None = Field(
        default=None, description="analogy: the assumed prior knowledge it maps onto"
    )
    breaks_down_at: Text | None = Field(
        default=None, description="analogy: where the mapping stops holding"
    )


class Diagram(Artefact):
    kind: DiagramKind
    shows: Text = Field(
        description=(
            "The one thing the reader takes from the picture, as a claim about the "
            f"subject. It becomes a Mermaid block of at most {MAX_DIAGRAM_NODES} nodes."
        )
    )


class PlanSection(Artefact):
    type: SectionType
    intent: Text = Field(description="What this section is for, not what it says")
    covers_outcomes: list[OutcomeId] = Field(
        description=f"Empty only on {', '.join(sorted(OUTCOME_EXEMPT))}"
    )
    estimated_minutes: PositiveMinutes
    notes_for_writer: Text = Field(
        description="Direction, not prose. The planner writes no lesson content."
    )
    diagram: Diagram | None = Field(default=None, description="At most one per section")
    examples: list[Example] | None = Field(
        default=None, description="Required on example sections, forbidden elsewhere"
    )


class Continuity(Artefact):
    """What removes the wave's read-dependency on the previous lesson's prose.

    Its absence is not a defect -- it is a routing decision. A lesson whose plan
    carries no continuity block is written serially instead of in the wave, because
    without it the writer would have to read the lesson before it.
    """

    example_domain: Text = Field(description="The running scenario the examples sit in")
    assumed_familiar: TextList = Field(
        description="Terms and skills the learner already holds coming in"
    )


class LessonMeta(Artefact):
    id: LessonId
    title: Text
    outcomes: list[OutcomeId] = Field(
        min_length=1, description="Every outcome id for this lesson, no more and no fewer"
    )
    estimated_minutes: PositiveMinutes
    terminology_introduced: TextList = Field(
        description=(
            "Only terms first defined in this lesson. These are spent from the module's "
            "cognitive_load budget ("
            + ", ".join(f"{band} {cap}" for band, cap in LOAD_BANDS.items())
            + "), shared with every other lesson in the module."
        )
    )
    references_previous: list[LessonId] = Field(
        description="Lessons this one builds on directly. The prose must cite each by title and id."
    )
    continuity: Continuity | None = Field(
        default=None,
        description=(
            "What the writer would otherwise read the previous lesson to learn. "
            "Omitting it serialises the lesson."
        ),
    )


class LessonPlan(Artefact):
    lesson: LessonMeta
    sections: list[PlanSection] = Field(
        min_length=1,
        description=(
            "In this relative order, though types may be omitted or repeated: "
            + ", ".join(SECTION_ORDER)
        ),
    )
