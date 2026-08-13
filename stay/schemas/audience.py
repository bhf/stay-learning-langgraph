"""`audience.yaml` -- who the course is for. Written first, depends on nothing.

An error here is the most expensive kind the pipeline can make: it is not wrong in a
way anything downstream can detect, it just quietly aims the course at the wrong
person. Every later stage builds on it and none of them can tell.
"""

from __future__ import annotations

from pydantic import Field

from stay.constants import MIN_MISCONCEPTIONS
from stay.schemas.common import (
    Artefact,
    ExperienceLevel,
    IsoDate,
    LessonId,
    Text,
    TextList,
)


class Misconception(Artefact):
    """A wrong model the learner already holds -- not a gap in what they know.

    The distinction is the whole value of this field. "Thinks a container is a
    lightweight virtual machine" is a misconception; "has never used containers" is a
    gap and belongs in prerequisites. A gap is filled by teaching and a misconception
    has to be dislodged first, which changes where the lesson goes in the sequence.
    """

    misconception: Text = Field(
        description="The belief the learner arrives holding, stated as they would state it"
    )
    correction: Text = Field(
        description=(
            "What is actually true, in one sentence. Write it as the accurate model "
            "rather than as a denial: 'not a virtual machine' leaves the learner with "
            "nothing to replace it with."
        )
    )
    # Optional rather than nullable: the writer prunes unset keys, so "not yet
    # assigned" reaches the disk as an absent key and has to read back as one.
    address_in: LessonId | None = Field(
        default=None,
        description=(
            "The lesson that corrects it. Leave unset -- the lessons do not exist yet. "
            "The curriculum designer backfills it."
        ),
    )


class Prerequisites(Artefact):
    assumed: TextList = Field(
        description="Skills the course takes for granted. It may use these without teaching them."
    )
    must_teach: TextList = Field(
        description=(
            "Skills the course has to supply. Disjoint from `assumed`, and every entry "
            "must later be covered by a lesson. Keep it short: each entry spends time "
            "the course has to find somewhere else."
        )
    )


class LearnerProfile(Artefact):
    experience: ExperienceLevel
    industry: Text = Field(description='The learner\'s domain, or "general"')
    language: Text = Field(description="BCP 47 tag")
    time_available: Text = Field(
        description=(
            "Verbatim from the user. Do not invent it. Must state both a total and a "
            "session length: the total decides scope, the session length decides how a "
            "module breaks into lessons."
        )
    )
    motivation: TextList = Field(
        min_length=1, description="What the learner wants to be able to do afterwards"
    )
    prerequisites: Prerequisites
    constraints: TextList = Field(
        description=(
            "What the learner cannot do during the course. Record only those that will "
            'change the design. "No cloud account available" changes every example; '
            '"learners are busy" changes nothing and dilutes the ones that matter.'
        )
    )
    common_misconceptions: list[Misconception] = Field(
        min_length=MIN_MISCONCEPTIONS,
        description=(
            f"At least {MIN_MISCONCEPTIONS}. Three sharp ones beat eight vague ones."
        ),
    )


class Audience(Artefact):
    learner_profile: LearnerProfile


class CourseBrief(Artefact):
    """What the pipeline starts from, before any artefact exists.

    The first four fields cannot be inferred without changing what the course is, so
    intake suspends and asks rather than guessing. An invented constraint becomes a
    real one for every stage after it.
    """

    topic: Text
    audience: Text = Field(description="Who the course is for, in the user's words")
    experience: ExperienceLevel
    time_available: Text
    industry: Text = "general"
    language: Text = "en"
    constraints: TextList = Field(default_factory=list)
    title: Text | None = None
    slug: Text | None = None
    created: IsoDate | None = None
