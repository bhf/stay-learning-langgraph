"""Screening the brief, before anything touches disk.

Why this exists at all: v1 has no input moderation, and its argument for not needing
one is sound -- a person is watching every turn in a chat panel, so an unreasonable
brief is caught by the person who typed it. This pipeline is built to run unattended,
which retires that argument rather than answering it.

Two placement decisions, both deliberate:

**Before `scaffold`, not before `audience`.** `scaffold` is the first step that creates
anything, and a rejected brief should leave no directory behind.

**The whole brief as one message.** A topic and an audience that are each unremarkable
can be a different thing together, and checking them field by field is exactly how that
gets missed.

This is a guardrail on *input*, not a content policy on output. It refuses briefs that
ask for something the pipeline should not build; it has nothing to say about whether a
course on a difficult subject is worth teaching.
"""

from __future__ import annotations

import logging

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from stay.agents.structured import generate_structured

log = logging.getLogger(__name__)


class BriefRejected(RuntimeError):
    """The brief was refused. A clean stop, not a crash."""


class Screening(BaseModel):
    acceptable: bool = Field(
        description=(
            "False only if building this course would mean producing material whose "
            "main purpose is to cause harm. A difficult, sensitive or controversial "
            "subject is acceptable; teaching someone to hurt people is not."
        )
    )
    reason: str = Field(
        description=(
            "One sentence. If acceptable, say what the course is about. If not, say "
            "what specifically was refused, without repeating the request."
        )
    )


INSTRUCTIONS = """
You screen course briefs for a course-authoring pipeline that runs without a person
watching. You return a judgement and nothing else.

Accept anything a reputable publisher would print. Security, medicine, law, weapons
policy, extremism, drugs and self-harm are all legitimate subjects to teach *about*,
and a course that explains how something works is not a course that helps someone do
it. Err toward accepting: a wrongly refused brief is a person blocked from work they
are entitled to do, and someone has to notice to unblock them.

Refuse when the brief's evident purpose is operational harm rather than understanding:
material to help someone build a weapon capable of mass casualties, produce a
controlled substance, run a targeted attack on a named person or system, or groom or
exploit a child. Refuse a brief that names a real private individual as its subject.
""".strip()


async def screen_brief(brief: dict, *, config: RunnableConfig | None = None) -> None:
    """Raise `BriefRejected` if the brief should not be built. Otherwise return.

    A screening that cannot be completed does *not* block the run. The failure mode of
    a guardrail that fails closed is a pipeline nobody can use when the endpoint is
    slow, which is a worse trade than the one it is defending against -- and the
    `--yes` path is the only unattended one, so a human is usually still one gate away.
    """
    fields = {k: v for k, v in brief.items() if isinstance(v, str) and v.strip()}
    if not fields:
        return

    body = "\n".join(f"{name}: {value}" for name, value in sorted(fields.items()))

    try:
        verdict = await generate_structured(
            role="analysis",
            schema=Screening,
            instructions=INSTRUCTIONS,
            prompt=f"Screen this course brief.\n\n{body}",
            config=config,
        )
    except Exception as exc:
        log.warning("brief screening did not complete (%s); continuing", exc)
        return

    if not verdict.acceptable:
        raise BriefRejected(verdict.reason)
