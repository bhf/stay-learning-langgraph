"""Instruction fragments shared by every stage.

In v1 each agent carried its own copy of the write procedure, the status cascade, the
stage gate and a report format -- roughly half of every file. None of that survives
here. The graph decides what runs and in what order, the store writes every file, and
staleness is derived from content hashes, so an agent that tried to do any of it would
be fighting the topology. What is left is the judgement, which is the only part a model
was ever needed for.

The reference documents are copied verbatim from v1's `instructional-design` skill and
are shipped in `stay/prompts/reference/`. Two of them -- `bloom-verbs.yaml` and
`house-style.yaml` -- are *also* read by the validator, from `stay/data/`. That the
same file feeds both the instruction and the enforcement is the single most defended
design decision in both predecessors, and `tests/unit/test_prompts.py` asserts the two
copies have not drifted.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Literal

from stay.constants import (
    LOAD_BANDS,
    MAX_DIAGRAM_LABEL_CHARS,
    MAX_DIAGRAM_NODES,
    MAX_OUTCOMES_PER_LESSON,
    MIN_MISCONCEPTIONS,
    MIN_OUTCOMES_PER_LESSON,
    SENTENCE_AVERAGE_WORDS_MAX,
    SENTENCE_WORDS_MAX,
    TIME_TOLERANCE,
)

REFERENCE_DIR = Path(__file__).parent / "reference"

Reference = Literal[
    "backward-design.md",
    "blooms-taxonomy.md",
    "cognitive-load.md",
    "assessment-design.md",
    "example-design.md",
    "diagram-design.md",
    "retrieval-and-spacing.md",
    "capstone-design.md",
    "house-style.yaml",
    "bloom-verbs.yaml",
]


@cache
def reference_text(name: str) -> str:
    path = REFERENCE_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"no reference document named {name!r} in {REFERENCE_DIR}")
    return path.read_text(encoding="utf-8").strip()


def reference(*names: Reference) -> str:
    """The named documents, tagged so the model can tell them from the instruction.

    v1 let the model decide at inference time which references to load, which is
    genuinely more flexible -- adding one was dropping a file in a directory. It also
    meant a stage could decline to read the document that would have told it the rule
    it then broke. Naming them per stage costs that flexibility and buys the guarantee.
    """
    return "\n\n".join(
        f'<reference name="{name}">\n{reference_text(name)}\n</reference>' for name in names
    )


#: What is true for every stage.
#:
#: The "you write no files" clause is not a restriction on an agent that could
#: otherwise write them -- these stages have no tools at all. The sentence exists
#: because a model told to produce an artefact will otherwise spend its output
#: describing where the artefact should go.
COMMON = """
You are one stage of a course generation pipeline. You return structured data and nothing
else: no files, no paths, no status updates, no summary of what you did. The pipeline
validates your output against the same rules described below, writes it to disk, and decides
what runs next. Prose outside the schema is discarded.

Work only from what you are given. If a decision needs a fact nobody has stated, say so in
the field the schema provides rather than inventing the fact, because an invented constraint
becomes a real one for every stage after you.

Fill every field. A field left vague is not a smaller commitment than a field filled in
wrongly; it is the same commitment, made by whoever reads it next.
""".strip()


def repair_instruction(defects: list[tuple[str, str, str]]) -> str:
    """Sent with a repair request rather than a first attempt.

    Defects name the rule and the location, so the useful instruction is to fix what is
    named and change nothing else. A model asked to "improve" an artefact will rewrite
    the parts that were already correct, which is how a repair loop turns into an
    oscillation -- and why the loop also stops on a round that failed to reduce the
    count.
    """
    listing = "\n".join(
        f"- [{code}] {where} {message}".replace("  ", " ").strip()
        for code, where, message in defects
    )
    return f"""
Your previous output failed validation. Return the whole artefact again, corrected.

{listing}

Change only what these defects name. Everything else was accepted, and rewriting it costs
another round of checks. If a defect cannot be fixed without changing something upstream of
you, fix what you can and leave the rest -- the pipeline will surface it.
""".strip()


#: Numbers the prompts quote, interpolated from the same symbols the validator compares
#: against. A limit stated to the writer and enforced at a different value is worse than
#: no limit at all, and stating it twice is how that happens.
LIMITS = {
    "min_misconceptions": MIN_MISCONCEPTIONS,
    "min_outcomes": MIN_OUTCOMES_PER_LESSON,
    "max_outcomes": MAX_OUTCOMES_PER_LESSON,
    "load_bands": ", ".join(f"{band} {cap}" for band, cap in LOAD_BANDS.items()),
    "time_tolerance": f"{TIME_TOLERANCE:.0%}",
    "sentence_average": SENTENCE_AVERAGE_WORDS_MAX,
    "sentence_max": SENTENCE_WORDS_MAX,
    "diagram_nodes": MAX_DIAGRAM_NODES,
    "diagram_label": MAX_DIAGRAM_LABEL_CHARS,
}
