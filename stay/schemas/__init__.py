"""Pydantic models for every artefact a course is made of.

Ported from `src/mastra/schemas/*.ts`, which were in turn ported from the prose spec at
`.github/skills/course-state/references/schema.md`. The progression is the point: a
626-line document a model had to read correctly every time became executable schemas,
so an invented enum value stopped being something the validator catches after the fact
and became something the schema declines to produce.

See `common.py` for the three decisions that shape all of them -- `Body` with no
`File`, optional-means-absent, and no discriminated unions in anything an agent writes.
"""

from __future__ import annotations

from stay.schemas.assessment import (
    Assessment,
    Checkpoint,
    Diagnostic,
    DiagnosticItem,
    FormativeItem,
    Summative,
)
from stay.schemas.audience import (
    Audience,
    CourseBrief,
    LearnerProfile,
    Misconception,
    Prerequisites,
)
from stay.schemas.common import Artefact, Note
from stay.schemas.course import (
    LESSON_ARTEFACTS,
    TOP_LEVEL_ARTEFACTS,
    ArtefactRef,
    CourseManifest,
    CourseMeta,
    ManifestLesson,
    ManifestModule,
    TopLevelArtefact,
)
from stay.schemas.curriculum import Curriculum, CurriculumLesson, CurriculumModule
from stay.schemas.leaves import (
    Exercise,
    Exercises,
    Glossary,
    GlossaryFragment,
    GlossaryTerm,
    MergedGlossaryTerm,
    Milestone,
    Project,
    ProjectMeta,
    ProseDraft,
    Quiz,
    QuizItem,
    QuizOption,
    RubricCriterion,
    RubricLevels,
)
from stay.schemas.lesson_plan import (
    Continuity,
    Diagram,
    Example,
    LessonMeta,
    LessonPlan,
    PlanSection,
)
from stay.schemas.outcomes import Outcome, Outcomes, OutcomesLesson

__all__ = [
    "LESSON_ARTEFACTS",
    "TOP_LEVEL_ARTEFACTS",
    "Artefact",
    "ArtefactRef",
    "Assessment",
    "Audience",
    "Checkpoint",
    "Continuity",
    "CourseBrief",
    "CourseManifest",
    "CourseMeta",
    "Curriculum",
    "CurriculumLesson",
    "CurriculumModule",
    "Diagnostic",
    "DiagnosticItem",
    "Diagram",
    "Example",
    "Exercise",
    "Exercises",
    "FormativeItem",
    "Glossary",
    "GlossaryFragment",
    "GlossaryTerm",
    "LearnerProfile",
    "LessonMeta",
    "LessonPlan",
    "ManifestLesson",
    "ManifestModule",
    "MergedGlossaryTerm",
    "Milestone",
    "Misconception",
    "Note",
    "Outcome",
    "Outcomes",
    "OutcomesLesson",
    "PlanSection",
    "Prerequisites",
    "Project",
    "ProjectMeta",
    "ProseDraft",
    "Quiz",
    "QuizItem",
    "QuizOption",
    "RubricCriterion",
    "RubricLevels",
    "Summative",
    "TopLevelArtefact",
]
