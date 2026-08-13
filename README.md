# Stay Learning — LangGraph edition

An agentic pipeline that authors a course from a topic and an audience, as a
[LangGraph](https://docs.langchain.com/oss/python/langgraph/) state machine with a
deterministic validator and [Langfuse](https://langfuse.com) tracing.

This is the third implementation of the same pipeline:

| | Runtime | Sequencing lives in |
|---|---|---|
| [stay-learning](https://github.com/bhf/stay-learning) | VS Code Copilot `.github/` | an agent's instructions |
| [stay-learning-mastra](https://github.com/bhf/stay-learning-mastra) | Mastra workflows + a CLI | three workflow graphs and two ledgers |
| this repo | LangGraph + a CLI | one graph |

What does not change is the part that matters: **courses are files**. `courses/<slug>/`
is a tree of YAML and Markdown that git can diff, a person can edit, and the viewer in
`web/` can render without this pipeline present. Nothing about a finished course depends
on LangGraph.

## Why a third version

Two reasons, both of which the earlier versions name as gaps in themselves.

**One graph instead of three processes.** The Mastra port split the pipeline across
`course new`, `course plan` and `course write` because a Mastra run does not outlive the
process that started it, so an approval given to the first command was gone by the time
the third ran. LangGraph's checkpointer removes that premise. A thread is a course,
`thread_id` is the slug, and the run id disappears. That also makes `course build` —
the whole pipeline end to end, unattended — possible for the first time.

**Python is the native language of the deterministic layer.** The original validator was
already 1666 lines of Python; the Mastra port re-wrote it in TypeScript and gained
nothing. Python reopens the door to statistical validation that neither predecessor can
express — punkt sentence segmentation, lemmatised term matching, readability banding,
corpus-frequency jargon detection. That layer is **designed and not built**: see
[statistical-layer-design.md](statistical-layer-design.md). This release ships strict
parity with the original validator first, because a measurable baseline is what makes
the next layer's effect legible.

See [PLAN.md](PLAN.md) for the full design and build order.

## Status

Under construction. Landed so far:

- [x] Toolchain verified, project scaffolded
- [ ] Schemas, store, validator (strict parity)
- [ ] Model config and structured output
- [ ] The graph
- [ ] Langfuse

## Setup

Requires [uv](https://docs.astral.sh/uv/). Python 3.13 is pinned in `.python-version`;
3.14 is deliberately excluded until every dependency publishes wheels for it.

```bash
uv sync
uv run pytest
```

The read-only commands need no API key:

```bash
uv run course validate courses/how-http-requests-travel
uv run course list
uv run course models
```

## Validation

`uv run course validate` runs every mechanical rule over a course and exits non-zero if
any fails. It is a strict parity port of the original `validate.py`: same codes, same
messages, same regexes, same WARN/FAIL semantics, same exit codes.

Parity is asserted, not asserted-to. `tests/parity/` vendors the original validator and
the fixture course it was developed against, then compares defect multisets and pass
counts run for run. One divergence is sanctioned and named in `stay/constants.py`
(`GLOSSARY_SORT_CASEFOLD`): the original sorted glossary terms by code point, so every
capitalised term sorted ahead of every lowercase one and correctly ordered files failed.
The Mastra port fixed that; so does this one.

## Licence

See the upstream repositories.
