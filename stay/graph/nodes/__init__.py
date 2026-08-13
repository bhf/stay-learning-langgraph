"""The nodes, grouped by the stage of the run they belong to.

Not yet implemented -- the topology lands first, deliberately. In v1 the order of the
stages was a paragraph in `course-orchestrator.agent.md` that a model had to read
correctly every time; in v2 it became four workflow graphs plus two ledgers that told
the graphs about each other. Here it is one graph, and **the topology is the
specification**: there is no path from the brief to the assessment that does not pass
through the outcomes, and no path to a lesson that does not pass through both gates.

Getting that shape compiled and renderable before any node does work means the shape
can be reviewed on its own, which is the one review that is hard to do later.

Every stub raises rather than returning an empty dict. A node that silently did
nothing would let a run reach `END` having written no course and reported success.
"""

# No `from __future__ import annotations` in this module, deliberately. LangGraph
# inspects the resolved annotation of a node's `config` parameter to decide whether to
# pass it, and postponed evaluation leaves it a string it cannot match -- so every node
# would silently stop receiving its config, and every model call underneath would
# become an orphan trace.
from langchain_core.runnables import RunnableConfig

from stay.graph.state import CourseState


def _pending(name: str, plan_step: str):
    """A node that has a place in the graph and no behaviour yet.

    `config` is typed rather than left as `Any` because LangGraph inspects the
    annotation to decide whether to hand the node its config -- and a node that does
    not receive it makes every model call underneath it an orphan trace.
    """

    async def node(state: CourseState, config: RunnableConfig | None = None) -> CourseState:
        raise NotImplementedError(
            f"{name} is not implemented yet (PLAN.md, build order step {plan_step})"
        )

    node.__name__ = name
    return node


# --- step 4: the design spine ---------------------------------------------------
intake = _pending("intake", "4")
ask_brief = _pending("ask_brief", "4")
moderate = _pending("moderate", "4")
scaffold = _pending("scaffold", "4")
audience = _pending("audience", "4")
curriculum = _pending("curriculum", "4")
outcomes = _pending("outcomes", "4")
assessment = _pending("assessment", "4")
design_gate_summary = _pending("design_gate_summary", "4")
design_gate_ask = _pending("design_gate_ask", "4")
design_gate_record = _pending("design_gate_record", "4")

# --- step 5: planning ------------------------------------------------------------
require_design = _pending("require_design", "5")
plan_module = _pending("plan_module", "5")
plan_gate_summary = _pending("plan_gate_summary", "5")
plan_gate_ask = _pending("plan_gate_ask", "5")
plan_gate_record = _pending("plan_gate_record", "5")

# --- step 6: the wave -------------------------------------------------------------
require_gates = _pending("require_gates", "6")
collect_lessons = _pending("collect_lessons", "6")
write_lesson = _pending("write_lesson", "6")
write_capstone = _pending("write_capstone", "6")
gather = _pending("gather", "6")
merge_glossary = _pending("merge_glossary", "6")
land_manifest = _pending("land_manifest", "6")
validate = _pending("validate", "6")

# --- step 7: repair ----------------------------------------------------------------
repair_seed = _pending("repair_seed", "7")
repair_round = _pending("repair_round", "7")
repair_report = _pending("repair_report", "7")

# --- terminal ----------------------------------------------------------------------
declined = _pending("declined", "4")

__all__ = [
    "ask_brief",
    "assessment",
    "audience",
    "collect_lessons",
    "curriculum",
    "declined",
    "design_gate_ask",
    "design_gate_record",
    "design_gate_summary",
    "gather",
    "intake",
    "land_manifest",
    "merge_glossary",
    "moderate",
    "outcomes",
    "plan_gate_ask",
    "plan_gate_record",
    "plan_gate_summary",
    "plan_module",
    "repair_report",
    "repair_round",
    "repair_seed",
    "require_design",
    "require_gates",
    "scaffold",
    "validate",
    "write_capstone",
    "write_lesson",
]
