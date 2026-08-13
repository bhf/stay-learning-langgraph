"""The four artefacts the wave writes: prose, exercises, quiz, capstone.

Grouped in one module because they share a property nothing upstream has: they are the
only artefacts a repair loop may rewrite. Everything before them was approved at a gate,
and silently editing an approved artefact turns the approval into a signature on a
document that has since changed. See `stay.validate.defect.REPAIRABLE`.

Each is written from the *plan*, not from its siblings, which is what lets all of them
run at once.
"""

from __future__ import annotations

from pydantic import Field

from stay.constants import MIN_QUIZ_OPTIONS
from stay.schemas.common import (
    Artefact,
    BloomLevel,
    ExerciseId,
    ExerciseKind,
    LessonId,
    MilestoneId,
    ModuleId,
    OutcomeId,
    PositiveMinutes,
    QuizItemId,
    QuizKind,
    RubricId,
    Text,
    TextList,
)

# --------------------------------------------------------------------- exercises


class Exercise(Artefact):
    """What the learner does after the lesson, with the lesson closed.

    Not the guided practice inside the prose, where the answer is a paragraph away.
    An exercise stands on its own, which is why it carries its own setup and why the
    solution is a separate field that can be withheld.
    """

    id: ExerciseId
    # The field name is `exercises`, not `assesses`. Carried over from v1's schema:
    # renaming it would silently invalidate every course already on disk, and the
    # viewer reads it too.
    exercises: OutcomeId = Field(
        description=(
            "The outcome this practises. Must belong to this lesson, and must be at "
            "`apply` or above -- below that there is nothing to practise and the quiz "
            "is the right instrument."
        )
    )
    kind: ExerciseKind
    estimated_minutes: PositiveMinutes
    setup: Text = Field(description="What the learner needs in place before starting")
    task: Text = Field(description="What to establish or produce, without being told how")
    hints: TextList = Field(
        min_length=1,
        description=(
            "Ordered least to most specific. None of them is the solution restated -- a "
            "hint that gives the answer is not a hint, it is an early surrender."
        ),
    )
    solution: Text
    success_criteria: Text = Field(
        description="What a correct attempt contains, so the learner can mark their own"
    )


class Exercises(Artefact):
    lesson: LessonId
    exercises: list[Exercise] = Field(min_length=1)


# -------------------------------------------------------------------------- quiz


class QuizOption(Artefact):
    text: Text
    correct: bool
    why_wrong: Text | None = Field(
        default=None,
        description=(
            "Required on every incorrect option. Write it as the correction the person "
            "who chose it needs, and make it wrong for that option alone rather than "
            "generically incorrect. If you cannot say why someone would believe an "
            "option, it is filler."
        ),
    )


class QuizItem(Artefact):
    id: QuizItemId
    assesses: OutcomeId
    bloom: BloomLevel = Field(description="Must not exceed the assessed outcome's level")
    kind: QuizKind
    prompt: Text
    options: list[QuizOption] | None = Field(
        default=None,
        description=(
            f"multiple_choice: at least {MIN_QUIZ_OPTIONS}, exactly one correct, "
            "why_wrong on the rest. Never 'all of the above' or 'none of the above' -- "
            "they test reading of the option list."
        ),
    )
    success_criteria: Text | None = Field(
        default=None, description="short_answer: what a correct response contains"
    )


class Quiz(Artefact):
    lesson: LessonId
    items: list[QuizItem] = Field(min_length=1)


# ---------------------------------------------------------------------- glossary


class GlossaryTerm(Artefact):
    term: Text
    definition: Text = Field(description="One sentence, in the course's own vocabulary")
    aliases: TextList = Field(default_factory=list)


class GlossaryFragment(Artefact):
    """What a lesson writer emits: only the terms its own lesson introduces.

    No `first_used` -- the merge step sets it, because only the pipeline knows the
    lesson order and only one step may write the merged file. Four writers re-sorting
    one glossary lose each other's terms without any of them failing.
    """

    lesson: LessonId
    terms: list[GlossaryTerm] = Field(
        description=(
            "Exactly the plan's terminology_introduced, no more and no fewer, "
            "alphabetical."
        )
    )


class MergedGlossaryTerm(GlossaryTerm):
    first_used: LessonId = Field(
        description="The lesson whose fragment carries the term. Exactly one does."
    )


class Glossary(Artefact):
    """Written by the pipeline, never by an agent. See `GlossaryFragment`."""

    terms: list[MergedGlossaryTerm]


# --------------------------------------------------------------------- capstone


class Milestone(Artefact):
    id: MilestoneId
    after: ModuleId
    title: Text
    task: Text
    produces: Text = Field(description="The artefact this milestone hands over")
    marked_by: list[RubricId] = Field(
        min_length=1,
        description=(
            "The rubric criteria first judgeable here. May not cite a criterion whose "
            "skill belongs to a later module -- the learner has not met it yet."
        ),
    )
    estimated_minutes: PositiveMinutes


class RubricLevels(Artefact):
    not_yet: Text
    developing: Text
    proficient: Text


class RubricCriterion(Artefact):
    id: RubricId
    criterion: Text
    assesses_skill: Text = Field(
        description="Verbatim from some module's skills_unlocked, character for character"
    )
    module: ModuleId
    levels: RubricLevels = Field(
        description=(
            "All distinct, each stating what the work *contains* rather than how good it "
            "is. A level naming the marker's opinion -- 'good', 'correctly', 'thorough' "
            "-- cannot be applied the same way by two markers, which is the whole point "
            "of having levels."
        )
    )


class ProjectMeta(Artefact):
    title: Text
    brief: Text = Field(description="The situation and what to hand in, never how to solve it")
    deliverables: TextList = Field(min_length=1)
    constraints: TextList
    estimated_minutes: PositiveMinutes


class Project(Artefact):
    """The capstone: the only artefact that tests integration.

    Its rubric maps to module-level `skills_unlocked` rather than to per-lesson
    outcomes, and coverage is checked in both directions. A criterion one lesson's
    outcome could satisfy alone belongs in that lesson's exercises.
    """

    project: ProjectMeta
    milestones: list[Milestone] = Field(
        min_length=1, description="Exactly one per module, in module order"
    )
    rubric: list[RubricCriterion] = Field(min_length=1)


# ------------------------------------------------------------------------ prose


class ProseDraft(Artefact):
    """The lesson writer's response: Markdown plus the glossary fragment's terms.

    One response rather than two, because the terms a lesson defines and the prose
    that defines them are one decision. Split across two calls they drift, and the
    validator's "fragment == plan terminology_introduced" check turns into a coin toss.
    """

    markdown: Text = Field(
        description=(
            "The complete lesson. One H1 matching the title, the outcomes preamble with "
            "each outcome statement verbatim, then one H2 per planned section in plan order."
        )
    )
    terms: list[GlossaryTerm] = Field(
        description="Exactly the plan's terminology_introduced, alphabetical"
    )
