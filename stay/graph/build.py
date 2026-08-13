"""The whole pipeline, as one graph.

Why this file exists: in v1 the order of the stages was a paragraph in
`course-orchestrator.agent.md` that a model had to read correctly every time. In v2 it
became four workflow graphs plus two ledgers that told the graphs about each other,
because a Mastra run does not outlive its process and an approval given to
`course new` was gone by the time `course write` started.

LangGraph's checkpointer removes that premise, so it is one graph. A thread is a
course, `thread_id` is the slug, and the run id -- which a person had to copy between
three commands in v2 -- disappears. **The topology is the specification.** There is no
path from the brief to the assessment that does not pass through the outcomes, and no
path to a lesson that does not pass through both gates. Topology cannot be skipped.

Three parts are structurally interesting and each is argued where it is built: the
gate triples, the module self-loop, and the deferred gather.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from stay.graph import nodes, routing
from stay.graph.state import CapstoneJob, CourseState, LessonJob

#: Transport failures and rate limits are worth another attempt unchanged. A schema
#: violation is not -- re-running the same prompt mostly reproduces it, because the
#: model was not unlucky, it misread. That retry lives next to the prompt, in
#: `agents/structured.py`, where the error can be shown to the model.
MODEL_RETRY = RetryPolicy(
    max_attempts=3,
    initial_interval=2.0,
    backoff_factor=2.0,
    max_interval=30.0,
    retry_on=routing.is_transient_model_error,
)


def build_graph() -> StateGraph:
    g = StateGraph(CourseState)

    # ---- intake ------------------------------------------------------------
    g.add_node("intake", nodes.intake)
    g.add_node("ask_brief", nodes.ask_brief)
    g.add_node("moderate", nodes.moderate, retry_policy=MODEL_RETRY)
    g.add_node("scaffold", nodes.scaffold)

    # ---- design ------------------------------------------------------------
    g.add_node("audience", nodes.audience, retry_policy=MODEL_RETRY)
    g.add_node("curriculum", nodes.curriculum, retry_policy=MODEL_RETRY)
    g.add_node("outcomes", nodes.outcomes, retry_policy=MODEL_RETRY)
    g.add_node("assessment", nodes.assessment, retry_policy=MODEL_RETRY)

    # ---- gate 1 ------------------------------------------------------------
    # Three nodes, not one, and this is the single most important structural
    # difference from v2. `interrupt()` replays its whole node on resume, so v2's
    # gate step -- which loaded the course, ran every validator, AND suspended --
    # would re-validate on every resume, and `record_gate` sitting below the
    # interrupt would run twice. So: everything expensive above, the ask alone in
    # the middle, the ledger write below.
    g.add_node("design_gate_summary", nodes.design_gate_summary)
    g.add_node("design_gate_ask", nodes.design_gate_ask)
    g.add_node("design_gate_record", nodes.design_gate_record)

    # ---- planning ----------------------------------------------------------
    g.add_node("require_design", nodes.require_design)
    g.add_node("plan_module", nodes.plan_module, retry_policy=MODEL_RETRY)

    # ---- gate 2 ------------------------------------------------------------
    g.add_node("plan_gate_summary", nodes.plan_gate_summary)
    g.add_node("plan_gate_ask", nodes.plan_gate_ask)
    g.add_node("plan_gate_record", nodes.plan_gate_record)

    # ---- the wave ----------------------------------------------------------
    g.add_node("require_gates", nodes.require_gates)
    g.add_node("collect_lessons", nodes.collect_lessons)
    g.add_node(
        "write_lesson", nodes.write_lesson, input_schema=LessonJob, retry_policy=MODEL_RETRY
    )
    g.add_node(
        "write_capstone", nodes.write_capstone, input_schema=CapstoneJob, retry_policy=MODEL_RETRY
    )
    # `defer=True` is the barrier. Without it this node runs once per arriving branch;
    # with it, once, after every pending task in the superstep has finished. Everything
    # below it writes files that more than one wave node would otherwise touch --
    # course.yaml, glossary.yaml, the run log -- which is what the barrier protects.
    # Four agents appending to one log lose each other's lines; one step writing four
    # lines does not.
    g.add_node("gather", nodes.gather, defer=True)
    g.add_node("merge_glossary", nodes.merge_glossary)
    g.add_node("land_manifest", nodes.land_manifest)
    g.add_node("validate", nodes.validate)

    # ---- repair ------------------------------------------------------------
    g.add_node("repair_seed", nodes.repair_seed)
    g.add_node("repair_round", nodes.repair_round, retry_policy=MODEL_RETRY)
    g.add_node("repair_report", nodes.repair_report)

    g.add_node("declined", nodes.declined)

    # ---- entry -------------------------------------------------------------
    # Four commands, one graph. `phase` says where the run joins the spine;
    # everything after that point is the same code for all of them.
    g.add_conditional_edges(
        START,
        routing.choose_entry,
        ["intake", "require_design", "require_gates", "repair_seed"],
    )

    # ---- intake, with the ask isolated -------------------------------------
    g.add_conditional_edges(
        "intake", routing.brief_complete, {"ask": "ask_brief", "ready": "moderate"}
    )
    # Answers land, and intake recomputes what is still missing rather than assuming
    # the answer filled everything -- a person may reply to two of three questions.
    g.add_edge("ask_brief", "intake")

    g.add_edge("moderate", "scaffold")
    g.add_edge("scaffold", "audience")
    g.add_edge("audience", "curriculum")
    g.add_edge("curriculum", "outcomes")
    g.add_edge("outcomes", "assessment")
    g.add_edge("assessment", "design_gate_summary")

    # ---- gate 1 ------------------------------------------------------------
    g.add_edge("design_gate_summary", "design_gate_ask")
    g.add_edge("design_gate_ask", "design_gate_record")
    g.add_conditional_edges(
        "design_gate_record",
        routing.after_design_gate,
        {"declined": "declined", "continue": "plan_module", "stop": END},
    )

    # ---- planning: a self-loop, one module per superstep -------------------
    # Not a `for` loop inside one node. It costs one checkpoint per module and buys
    # three things a closure cannot have: a crash in module four keeps modules one to
    # three, each module gets its own retry budget and its own trace span, and the
    # loop is visible in the compiled graph rather than hidden.
    g.add_conditional_edges(
        "require_design", routing.gate_verdict, {"blocked": "declined", "ok": "plan_module"}
    )
    g.add_conditional_edges(
        "plan_module", routing.more_modules, {"more": "plan_module", "done": "plan_gate_summary"}
    )

    # ---- gate 2 ------------------------------------------------------------
    g.add_edge("plan_gate_summary", "plan_gate_ask")
    g.add_edge("plan_gate_ask", "plan_gate_record")
    g.add_conditional_edges(
        "plan_gate_record",
        routing.after_plan_gate,
        {"declined": "declined", "continue": "require_gates", "stop": END},
    )

    # ---- the wave ----------------------------------------------------------
    g.add_conditional_edges(
        "require_gates", routing.gate_verdict, {"blocked": "declined", "ok": "collect_lessons"}
    )
    g.add_conditional_edges(
        "collect_lessons",
        routing.fan_out_wave,
        ["write_lesson", "write_capstone", "gather"],
    )
    g.add_edge("write_lesson", "gather")
    g.add_edge("write_capstone", "gather")
    g.add_edge("gather", "merge_glossary")
    # Order matters and is not arbitrary: the manifest claims the glossary is current,
    # so landing it before the merge would be saying so before it was true.
    g.add_edge("merge_glossary", "land_manifest")
    g.add_edge("land_manifest", "validate")
    g.add_conditional_edges(
        "validate", routing.after_validate, {"repair": "repair_seed", "stop": END}
    )

    # ---- the bounded loop --------------------------------------------------
    # LangGraph has no `dountil`, and does not need one: the entry edge runs the body
    # once, and the conditional edge back to the body is the `until`. The bound lives
    # in the state because the checkpointer has to be able to answer "which round is
    # this?" after a crash mid-round.
    g.add_edge("repair_seed", "repair_round")
    g.add_conditional_edges(
        "repair_round", routing.repair_again, {"again": "repair_round", "done": "repair_report"}
    )
    g.add_edge("repair_report", END)

    # A guard refusing is a clean exit. A person saying no is not a crash.
    g.add_edge("declined", END)

    return g
