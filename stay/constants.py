"""The vocabulary both halves of the pipeline have to agree about.

Why this file exists: the agents are told the rules in prose and the validator
enforces them in code, and every previous version of this pipeline kept those two
statements in different files. v1 hardcoded `20` and `30` in `validate.py` while
`house-style.yaml` also stated them, and left a comment asking whoever edits one
to remember the other -- which is a drift report filed in advance. v2 fixed half
of it by exporting the numbers from `schemas/common.ts` and interpolating them
into the prompts.

So: every threshold lives here once. The prompts interpolate these symbols and the
validator compares against them, which makes it impossible for a limit to mean one
thing to the writer and another to the checker. The two values that are also stated
in `data/house-style.yaml` are *read from it* and asserted at import, because that
file is a learner-facing document a person edits by hand and the code has to follow
it rather than the other way round.

Ported from `validate.py:32-126` and `src/mastra/schemas/common.ts`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import yaml

DATA = Path(__file__).parent / "data"

SCHEMA_VERSION: Final = 1

# --------------------------------------------------------------- sanctioned drift

# v1 sorted glossary terms with a bare `sorted()`, which is code-point ordered, so
# every capitalised term ("Content-Length", "IP address", "SNI", "TTL") sorted ahead
# of every lowercase one and a correctly ordered glossary failed. That is 5 of the
# 12 defects v1 reports on its own fixture course. v2 fixed it with `key=str.lower`
# and so do we.
#
# This is the ONE behavioural divergence from v1, and `tests/parity/` asserts it is
# the only one: it compares against v1's defect multiset minus exactly the five keys
# this flag accounts for, so any other drift still fails the build.
GLOSSARY_SORT_CASEFOLD: Final = True


def sort_terms(terms: list[str]) -> list[str]:
    """Alphabetical order for glossary terms, case-insensitively.

    A reader looking up "TTL" does not expect it filed before "certificate".
    """
    return sorted(terms, key=str.lower) if GLOSSARY_SORT_CASEFOLD else sorted(terms)


# ------------------------------------------------------------------------ sections

# Sections appear in this relative order. Types may be omitted or repeated, never
# reordered: motivation after theory is a lesson explaining why the learner should
# have cared about what they have already read.
SECTION_ORDER: Final = [
    "introduction",
    "motivation",
    "theory",
    "example",
    "guided_practice",
    "independent_practice",
    "reflection",
    "summary",
    "next_lesson",
]
# These three carry no outcome because they are the seams of the lesson rather than
# part of what it teaches.
OUTCOME_EXEMPT: Final = {"introduction", "summary", "next_lesson"}

MIN_OUTCOMES_PER_LESSON: Final = 3
MAX_OUTCOMES_PER_LESSON: Final = 5
MIN_MISCONCEPTIONS: Final = 3

# --------------------------------------------------------------------------- bloom

# Ordered, because an assessment item may sit at or below the level of the outcome it
# assesses but never above it.
BLOOM_ORDER: Final = ["remember", "understand", "apply", "analyze", "evaluate", "create"]
BLOOM_LEVELS: Final = set(BLOOM_ORDER)
# Below `apply` there is nothing to practise, so recall outcomes are the quiz's job.
PRACTICE_FLOOR: Final = BLOOM_ORDER.index("apply")

BLOOM_VERB_DATA: Final = DATA / "bloom-verbs.yaml"
FALLBACK_BANNED: Final = {"understand", "know", "learn", "appreciate", "comprehend", "grasp"}

# ----------------------------------------------------------------------- item kinds

ASSESSMENT_KINDS: Final = {"question", "task", "prediction", "comparison", "scenario"}
EXERCISE_KINDS: Final = {"hands_on", "analysis", "design"}
QUIZ_KINDS: Final = {"multiple_choice", "short_answer"}
PROBE_KINDS: Final = {"misconception", "prerequisite"}

# ------------------------------------------------------------------------ examples

# Each kind's required fields. A kind permits no other kind's fields, so a `worked`
# example carrying `breaks_down_at` fails as the mislabelled analogy it is.
EXAMPLE_FIELDS: Final = {
    "worked": {"steps"},
    "completion": {"steps", "learner_completes"},
    "contrasting": {"cases", "varies"},
    "non_example": {"why_not"},
    "analogy": {"maps_to", "breaks_down_at"},
}
EXAMPLE_KINDS: Final = set(EXAMPLE_FIELDS)
EXAMPLE_OPTIONAL: Final = set().union(*EXAMPLE_FIELDS.values())
# Only these two show the learner how the thing is done. The rest explain, compare and
# bound it, which is not enough on its own once an outcome asks for performance.
EXAMPLE_PROCEDURAL: Final = {"worked", "completion"}
# A procedure with fewer steps than this is a definition with a colon.
MIN_EXAMPLE_STEPS: Final = 3
MIN_CONTRASTING_CASES: Final = 2
# `steps` and `cases` are labels for the writer. Past this length the planner is writing
# the lesson, which is the other agent's job.
MAX_LABEL_WORDS: Final = 15

# -------------------------------------------------------------------------- rubrics

RUBRIC_LEVELS: Final = ("not_yet", "developing", "proficient")
# A rubric level naming the marker's opinion instead of a property of the work cannot be
# applied the same way by two markers, which is the whole point of having levels.
RUBRIC_VAGUE: Final = re.compile(
    r"\b(good|well|excellent|poor|adequate|satisfactory|properly|correctly|"
    r"appropriately|effectively|thoroughly|sufficient|strong|weak)\b",
    re.I,
)

# ------------------------------------------------------------------------- diagrams

# Mermaid is the only diagram format, so a diagram is regenerated with the lesson that
# carries it. Each plan `kind` maps to the keywords the block may open with.
DIAGRAM_KEYWORDS: Final = {
    "flowchart": ("flowchart", "graph"),
    "sequence": ("sequenceDiagram",),
    "state": ("stateDiagram-v2", "stateDiagram"),
    "class": ("classDiagram",),
    "er": ("erDiagram",),
    "timeline": ("timeline",),
    "mindmap": ("mindmap",),
    "journey": ("journey",),
    "gitgraph": ("gitGraph",),
}
DIAGRAM_KINDS: Final = set(DIAGRAM_KEYWORDS)
DIAGRAM_FIELDS: Final = {"kind", "shows"}
# The renderer sizes each node to fit its text, so a label that is a sentence pushes the
# layout apart and the edges cross whatever room is left. Labels name the thing; the
# paragraph around the diagram does the explaining.
MAX_DIAGRAM_LABEL_CHARS: Final = 30
MAX_DIAGRAM_EDGE_LABEL_CHARS: Final = 24
# Past this the automatic layout stops producing anything followable, and the diagram has
# stopped being one idea.
MAX_DIAGRAM_NODES: Final = 12
MERMAID_BLOCK: Final = re.compile(r"^```mermaid[^\n]*\n(.*?)^```", re.M | re.S)
# Node text between the shape delimiters. `>` is deliberately not an opener: it would match
# the head of every `-->` arrow and swallow the node after it.
DIAGRAM_NODE_LABEL: Final = re.compile(
    r'(?:\[\[|\[\(|\(\(|\{\{|\[|\(|\{)\s*"?(.*?)"?\s*(?:\]\]|\)\]|\)\)|\}\}|\]|\)|\})'
)
DIAGRAM_EDGE_LABEL: Final = re.compile(r'\|\s*"?(.*?)"?\s*\|')
# A sequence diagram carries its text after the arrow rather than inside a shape.
DIAGRAM_MESSAGE: Final = re.compile(r"(?:--?>>|--?>|--?x|--?\)|<<-->>|<<->>)[^:]*:\s*(.+)$")

# ----------------------------------------------------------------------------- quiz

LAZY_OPTION: Final = re.compile(r"^\s*(all|none|any) of (the|these) above", re.I)
MIN_QUIZ_OPTIONS: Final = 3

# ---------------------------------------------------------------------------- prose

OUTCOMES_PREAMBLE: Final = "By the end of this lesson you will be able to:"
EMOJI: Final = re.compile("[\U0001f300-\U0001faff☀-➿]")

# ---------------------------------------------------------------------------- stages

STAGE_ORDER: Final = ["audience", "curriculum", "outcomes", "assessment"]
ARTEFACT_STATUSES: Final = {"missing", "current", "stale"}
COURSE_STATUSES: Final = {"draft", "planned", "authored"}

# `cognitive_load` is a budget set during curriculum design, before any lesson is planned.
# These are the ceilings on new terminology it commits the module to. The count is derived
# from the plans rather than stored, so it cannot drift.
LOAD_BANDS: Final = {"low": 6, "medium": 10, "high": 15}
TIME_TOLERANCE: Final = 0.15

# ------------------------------------------------------------------------- id shapes

MODULE_ID: Final = re.compile(r"^m\d{2}$")
LESSON_ID: Final = re.compile(r"^m\d{2}-l\d{2}$")
OUTCOME_ID: Final = re.compile(r"^m\d{2}-l\d{2}-o\d+$")
FORMATIVE_ID: Final = re.compile(r"^m\d{2}-l\d{2}-a\d+$")
EXERCISE_ID: Final = re.compile(r"^m\d{2}-l\d{2}-x\d+$")
QUIZ_ITEM_ID: Final = re.compile(r"^m\d{2}-l\d{2}-q\d+$")
EXAMPLE_ID: Final = re.compile(r"^m\d{2}-l\d{2}-e\d+$")
DIAGNOSTIC_ID: Final = re.compile(r"^dg\d+$")
CHECKPOINT_ID: Final = re.compile(r"^cp-m\d{2}$")
MILESTONE_ID: Final = re.compile(r"^pm\d+$")
RUBRIC_ID: Final = re.compile(r"^rc\d+$")


def module_of(lesson_id: str) -> str:
    return lesson_id[:3]


def lesson_of(item_id: str) -> str:
    return item_id[:7]


# --------------------------------------------- house style, read rather than restated

_HOUSE_STYLE: Final = yaml.safe_load((DATA / "house-style.yaml").read_text(encoding="utf-8"))
_LIMITS: Final = _HOUSE_STYLE["limits"]

#: Enforced against lesson Markdown. Derived from the file rather than restated, because
#: `house-style.yaml` is also what the lesson writer is shown, and a limit the writer is
#: told and the checker does not enforce is worse than no limit at all.
SENTENCE_AVERAGE_WORDS_MAX: Final[int] = _LIMITS["sentence_average_words_max"]
SENTENCE_WORDS_MAX: Final[int] = _LIMITS["sentence_words_max"]
PARAGRAPH_SENTENCES: Final = tuple(_LIMITS["paragraph_sentences"])

#: Each of these tells a stuck learner their difficulty is not real. "simply" and "easy"
#: were here too and are not any more: they are also the natural way to describe an idea
#: once it has landed, and that line is drawn by the exemplar in house-style.yaml rather
#: than by a regex that cannot tell the two uses apart.
BANNED_WORDS: Final[list[str]] = list(_HOUSE_STYLE["banned_words"])
BANNED_PROSE: Final = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in BANNED_WORDS) + r")\b", re.I
)

# The parity contract, asserted rather than commented. v1 hardcoded these three values
# beside the data file that also stated them, and left a note asking the next editor to
# change both. If house-style.yaml is edited into a shape the validator cannot express,
# this fails at import rather than silently enforcing yesterday's rule.
assert SENTENCE_AVERAGE_WORDS_MAX == 20, (
    f"house-style.yaml sets sentence_average_words_max={SENTENCE_AVERAGE_WORDS_MAX}; "
    "v1 enforced 20. Update the parity baseline in the same commit as the style change."
)
assert SENTENCE_WORDS_MAX == 30, (
    f"house-style.yaml sets sentence_words_max={SENTENCE_WORDS_MAX}; v1 enforced 30. "
    "Update the parity baseline in the same commit as the style change."
)
assert BANNED_WORDS == ["just", "obviously", "of course"], (
    f"house-style.yaml banned_words is {BANNED_WORDS}; v1's BANNED_PROSE matched "
    "just|obviously|of course. Update the parity baseline in the same commit."
)
