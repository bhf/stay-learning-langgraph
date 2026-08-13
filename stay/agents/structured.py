"""Asking a model for an artefact, and insisting it be the right shape.

Why the retry lives here and not in the node's `RetryPolicy`: they are retries of
different things. A `RetryPolicy` re-runs a node after a transport failure, which is
correct and is where it stays. A schema violation is not transport -- re-running the
same prompt unchanged mostly reproduces it, because the model was not unlucky, it
misread. **The useful retry is the one that shows the model its own error**, and that
can only happen next to the prompt.

LangGraph agrees by default, incidentally: `RetryPolicy.retry_on` deliberately excludes
`ValueError`, so a Pydantic `ValidationError` is not retried unless you ask. We do not
ask; we handle it here where the error text is available.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from stay.config.models import Role, concurrency_gate, model_for

log = logging.getLogger(__name__)

#: One repair turn. A second adds cost and rarely adds information: a model that
#: cannot satisfy the schema when shown its own error usually cannot satisfy it at
#: all, and the failure is worth surfacing rather than spending more on.
SCHEMA_REPAIR_ATTEMPTS = 1


class StructuredOutputError(RuntimeError):
    """The model could not produce the shape, twice.

    Carries the raw text, because the most common cause is truncation and the only
    way to see that is to look at where it stopped.
    """

    def __init__(self, role: Role, schema: type[BaseModel], detail: str, raw: str = "") -> None:
        super().__init__(f"{schema.__name__} from the {role} model: {detail}")
        self.role = role
        self.schema = schema
        self.detail = detail
        self.raw = raw


#: Native structured output, on both paths, and it has to be both.
#:
#: `json_schema` is the provider-side feature and the more reliable of the two on
#: current Claude models, so it is right for the direct path on its own merits.
#:
#: It is not optional on the proxy path. `tools/claude-proxy` runs each child with
#: Claude Code's scaffolding switched off -- literally `--tools ''` -- so there is no
#: tool for `function_calling` to call, and a request in that mode comes back as
#: ordinary prose with `parsed` and `parsing_error` both None. What the proxy does
#: implement is `response_format: {type: json_schema}`, which it maps onto the CLI's
#: own `--json-schema` flag; that is the whole reason it can drive this pipeline.
STRUCTURED_OUTPUT_METHOD = "json_schema"


async def generate_structured[T: BaseModel](
    *,
    role: Role,
    schema: type[T],
    instructions: str,
    prompt: str,
    config: RunnableConfig | None = None,
) -> T:
    """One model call, validated, with a repair turn if the shape is wrong.

    `config` is threaded explicitly rather than picked up ambiently, and the keyword
    is required. LangGraph hands a node its config; `asyncio.gather` does not propagate
    it, so a lesson's three concurrent calls would otherwise become three orphan traces
    hanging off nothing. Making it a required keyword turns forgetting it into a
    `TypeError` at the call site instead of a puzzle in Langfuse a week later.
    """
    model = model_for(role)
    structured = model.with_structured_output(
        schema, method=STRUCTURED_OUTPUT_METHOD, include_raw=True
    )

    messages: list[Any] = [SystemMessage(instructions), HumanMessage(prompt)]

    async with concurrency_gate():
        for attempt in range(SCHEMA_REPAIR_ATTEMPTS + 1):
            result = await structured.ainvoke(messages, config=config)

            parsed = result.get("parsed")
            if parsed is not None:
                return parsed  # type: ignore[return-value]

            error = result.get("parsing_error")
            raw = _text_of(result.get("raw"))
            if attempt == SCHEMA_REPAIR_ATTEMPTS:
                raise StructuredOutputError(role, schema, str(error), raw)

            log.warning(
                "%s did not match %s, asking again with the error", role, schema.__name__
            )
            # Show it what it produced and what was wrong with it. Appending rather
            # than restarting keeps the original instructions in view, so the repair
            # turn is a correction rather than a second first attempt.
            messages += [
                result["raw"],
                HumanMessage(
                    "That did not match the required schema:\n\n"
                    f"{error}\n\n"
                    "Return the same content, corrected. Change only what the error "
                    "names. If the previous answer was cut off, it was too long -- "
                    "say less rather than dropping required fields."
                ),
            ]

    raise AssertionError("unreachable")


def _text_of(message: Any) -> str:
    if message is None:
        return ""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    return str(content)
