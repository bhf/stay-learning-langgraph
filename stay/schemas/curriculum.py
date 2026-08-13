"""`curriculum.yaml` -- the module and lesson sequence. Upstream: audience.yaml.

Also the stage that writes the module/lesson skeleton into `course.yaml` and backfills
`address_in` onto each misconception in `audience.yaml`. That backfill is the one
permitted cross-stage edit in the whole pipeline, and it deliberately does not cascade
staleness: it records a decision this stage just made about a file it did not
otherwise touch.
"""

from __future__ import annotations

from pydantic import Field

from stay.constants import LOAD_BANDS
from stay.schemas.common import (
    Artefact,
    CognitiveLoad,
    LessonId,
    ModuleId,
    PositiveMinutes,
    Text,
    TextList,
)


class CurriculumLesson(Artefact):
    id: LessonId
    title: Text
    depends_on: list[LessonId] = Field(
        description="Lesson ids, earlier entries only. Acyclic and backward-looking."
    )
    estimated_minutes: PositiveMinutes


class CurriculumModule(Artefact):
    id: ModuleId
    title: Text
    rationale: Text = Field(
        description="Why this position in the sequence, not what the module contains"
    )
    skills_unlocked: TextList = Field(
        min_length=1,
        description=(
            "Module-level capabilities. The capstone rubric marks these, and it quotes "
            "them verbatim, so write each one as something a person could be observed doing."
        ),
    )
    depends_on: list[ModuleId] = Field(description="Module ids, earlier entries only")
    estimated_minutes: PositiveMinutes
    cognitive_load: CognitiveLoad = Field(
        description=(
            "A budget for new terminology, not a description of difficulty. It caps how "
            "many terms the module's lessons may introduce between them: "
            + ", ".join(f"{band} {cap}" for band, cap in LOAD_BANDS.items())
            + ". The count is derived from the plans, so this is spent rather than audited."
        )
    )
    load_justification: Text = Field(description="Names the specific load sources")
    lessons: list[CurriculumLesson] = Field(min_length=1)


class Curriculum(Artefact):
    modules: list[CurriculumModule] = Field(min_length=1)
