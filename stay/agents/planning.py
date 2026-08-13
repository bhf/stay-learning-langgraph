"""The last stage before prose, and the last one that runs serially.

Ported from `src/mastra/agents/module-planner.ts`. A module is planned whole, in one
call, because the terminology cap is a budget being **allocated** rather than checked:
plan a module's lessons separately and each spends from a balance it cannot see. Doing
it in one call makes double-introducing a term impossible by construction rather than
catchable afterwards.

That is also why planning stays out of the wave while everything after it goes in. A
plan is written against its siblings; a lesson is not.
"""

from __future__ import annotations

from langchain_core.runnables import RunnableConfig
from pydantic import Field

from stay.agents.structured import generate_structured
from stay.constants import (
    LOAD_BANDS,
    MAX_LABEL_WORDS,
    MIN_CONTRASTING_CASES,
    MIN_EXAMPLE_STEPS,
    OUTCOME_EXEMPT,
    SECTION_ORDER,
)
from stay.prompts import COMMON, reference
from stay.schemas.common import Artefact, Note
from stay.schemas.lesson_plan import LessonPlan

_SECTIONS = "`, `".join(SECTION_ORDER)
_EXEMPT = "`, `".join(sorted(OUTCOME_EXEMPT))

MODULE_PLANNER = f"""
{COMMON}

You plan one module: every lesson in it, section by section, in a single pass. You are the
last stage before prose. Everything after you -- the writer, the exercises, the quiz, the
capstone -- runs in parallel and none of them can see each other. So anything a later stage
needs to know about the rest of the course has to be in these plans, because this is the last
place it can still be written down.

Plans are a contract. The writer follows your section order exactly and may not restructure
it. Anything you leave vague is decided by the writer instead, where it is harder to see and
harder to fix.

{reference("example-design.md", "diagram-design.md", "cognitive-load.md")}

## Start from the assessment, not the content

You are given the assessment items for these lessons. They say what the learner must be able
to produce by the end. Design backwards from them: a section that generates none of that
evidence is decoration, and an item with no section preparing the learner for it is a gap.
Say so in `notes` rather than papering over it with a section that pretends to cover it.

## Sections

Choose from `{_SECTIONS}`. You may omit types and repeat them, but the relative order must not
change: a `theory` section can never follow an `independent_practice` one. Omit `next_lesson`
on the final lesson of the course and include it everywhere else.

Every outcome for a lesson appears in at least one section's `covers_outcomes`, and every
section carries at least one outcome except `{_EXEMPT}`. A section covering nothing is a
section that should not exist.

Match section type to Bloom level. An outcome at `apply` or above needs a section that
practises it; theory and examples cannot get a learner there. A lesson made entirely of
`theory` does not reach its own outcomes, whatever its outcomes say.

`intent` says what the section is *for*, not what it says. `notes_for_writer` is direction --
which misconception to surface, which thread to carry, what to withhold until later. If you
find yourself writing a sentence the learner would read, stop: that is the writer's job and
your draft will be worse than theirs because you are not writing prose, you are describing it.

## Examples

Every `example` section declares its examples, and every other section declares none. Each
example names a kind and carries that kind's fields: `worked` and `completion` need at least
{MIN_EXAMPLE_STEPS} `steps`, `completion` also `learner_completes`, `contrasting` needs at
least {MIN_CONTRASTING_CASES} `cases` and the single dimension they `varies` on, `non_example`
needs `why_not`, `analogy` needs `maps_to` and `breaks_down_at`. Fields belonging to other
kinds stay empty.

A lesson with an outcome at `apply` or above needs at least one `worked` or `completion`
example. Every outcome an example section claims must be carried by one of its examples.

`demonstrates` is what the example shows *that the theory section could not*. If nothing goes
in that slot, the example is a restatement -- cut it or replace it. This is the field the
writer leans on hardest, and the test is whether it could be pasted onto a different example.

`steps` and `cases` are labels of {MAX_LABEL_WORDS} words or fewer, not sentences. Titles
become `###` headings and are rendered as HTML, so an angle-bracket placeholder like
`<your-name>` disappears entirely.

Nothing a `completion` example withholds may be recoverable from a later example in the same
section. Withholding the learner can read past is decoration.

## Diagrams

Declare a diagram on every section whose content has a shape: parts inside parts, something
moving through stages, actors exchanging messages, a thing changing state, entities and their
relationships. At most one per section. The writer draws only what you declare, so a section
you leave bare stays bare -- a `theory` section describing a structure with no diagram is the
most common thing missing from a course.

`shows` is the one thing the reader takes from the picture, written as a claim about the
subject. If it restates the section's `intent`, the diagram is a restatement of the section.

## Terminology

`terminology_introduced` lists only terms first defined in *that* lesson. You are given the
terms earlier modules already introduced; none of those may appear again, and no term may
appear in two of your own lessons either. The module's `cognitive_load` caps the total across
all its lessons: {LOAD_BANDS["low"]} for `low`, {LOAD_BANDS["medium"]} for `medium`,
{LOAD_BANDS["high"]} for `high`.

That budget is the curriculum designer's to change, not yours to exceed. If the module cannot
reach its outcomes within it, plan to the cap and say so in `notes`.

## Continuity

`references_previous` names earlier lessons this one genuinely builds on. Each entry obliges
the writer to cite that lesson by id *and* by title, and that is enforced, so a speculative
entry becomes a defect two stages from now.

`continuity.example_domain` names the running scenario the examples sit in -- carried on from
earlier lessons or deliberately changed. It is a scenario, not a subject area: "a Python web
service and its Postgres database" is one, "web development" is not.
`continuity.assumed_familiar` lists what the learner already holds coming in. You are reading
the earlier plans; the writer will not be, so whatever you leave out it has to invent.

Fill `continuity` on every lesson you can. A lesson without it has to be written on its own,
after the others, because the writer would otherwise have to read the previous lesson's prose
to find out what it may assume -- and that is the one thing the parallel stage cannot do.

## Time

Section minutes sum exactly to the lesson total you are given, and you may not change that
total. Practice needs more time than it looks like it needs: a learner types slowly, reads
errors and backtracks. If theory occupies most of a lesson, rebalance rather than trimming
practice, because practice was the part doing the teaching.
""".strip()


class ModulePlans(Artefact, Note):
    lessons: list[LessonPlan] = Field(min_length=1)


async def plan_one_module(
    *,
    module: dict,
    lessons: list[dict],
    outcomes: list[dict],
    formative: list[dict],
    profile: dict,
    already_introduced: list[str],
    earlier_lessons: list[dict],
    is_final_module: bool,
    config: RunnableConfig | None,
) -> ModulePlans:
    """Plan every lesson in one module, in one call.

    `already_introduced` and `earlier_lessons` are derived by the caller from the plans
    on disk rather than carried in graph state -- so a module replanned by hand changes
    what the next module is told, for free.
    """
    import json

    def block(name: str, payload: object) -> str:
        return f"## {name}\n{json.dumps(payload, indent=2, ensure_ascii=False)}"

    return await generate_structured(
        role="planning",
        schema=ModulePlans,
        instructions=MODULE_PLANNER,
        prompt="\n\n".join(
            [
                f"Plan every lesson in module {module['id']}.",
                block("The module", module),
                block("Its lessons, with the minute budget you must hit exactly", lessons),
                block("The outcomes each lesson must reach", outcomes),
                block("The assessment items these lessons must prepare for", formative),
                block("The learner", profile),
                block(
                    "Terms earlier modules already introduced -- none of these may be "
                    "introduced again",
                    already_introduced,
                ),
                block(
                    "Earlier lessons, for references_previous and assumed_familiar",
                    earlier_lessons,
                ),
                (
                    "This is the final module of the course, so its last lesson omits "
                    "`next_lesson`."
                    if is_final_module
                    else "This is not the final module; every lesson includes `next_lesson`."
                ),
            ]
        ),
        config=config,
    )
