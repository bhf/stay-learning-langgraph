"""`course` -- the command line.

argparse, stdlib. v2 hand-rolled its flag parsing "with no dependency and no
cleverness"; argparse is the same bargain with `--help` included.

**The only module that prints.** Everything under it returns values, which is what
lets the same functions be called from a graph node where stdout is not a channel.

Exit codes, ported from `validate.py:main` and v2's `cli/index.ts`:

    0  clean, or suspended at a gate -- a gate waiting is not a failure
    1  defects remain, a gate was declined, or a guard blocked the run
    2  could not run: usage, no such course, no courses/ directory

The distinction between 1 and 2 is the one worth keeping: 2 means *the tool* could not
run, so a missing dependency never gets reported as a defect in somebody's lesson.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from stay import store
from stay.config import models, settings
from stay.validate import validate_course

USAGE_ERROR = 2


# --------------------------------------------------------------------- read-only


def cmd_list(_args: argparse.Namespace) -> int:
    slugs = store.list_course_slugs()
    if not slugs:
        print(f"No courses in {settings.load().courses_dir}")
        return 0
    for slug in slugs:
        print(slug)
    return 0


def cmd_models(_args: argparse.Namespace) -> int:
    for role, model in models.model_table():
        print(f"{role:<9} {model}")
    hint = models.credentials_hint()
    if hint:
        print(f"\n{hint}", file=sys.stderr)
    return 0


def cmd_settings(_args: argparse.Namespace) -> int:
    for name, value in settings.load().table():
        print(f"{name:<18} {value}")
    return 0


def _each_slug(args: argparse.Namespace) -> list[str]:
    """The `all courses if no argument` idiom, shared by validate and status."""
    return list(args.slugs) if args.slugs else store.list_course_slugs()


def cmd_validate(args: argparse.Namespace) -> int:
    slugs = _each_slug(args)
    if not slugs:
        print(f"No courses in {settings.load().courses_dir}", file=sys.stderr)
        return USAGE_ERROR

    failures = warnings = passed = 0
    for slug in slugs:
        root = store.course_dir(slug)
        if not root.is_dir():
            print(f"No such course: {slug}", file=sys.stderr)
            return USAGE_ERROR

        print(f"\n{slug}")
        report = validate_course(
            root,
            strict=args.strict,
            verbose=args.verbose,
            quiet=False,
            scope=slug if len(slugs) > 1 else "",
        )
        failures += len(report.failures())
        warnings += len(report.warnings())
        passed += report.passed

    print()
    if failures:
        print(f"{failures} FAILED, {passed} passed")
        return 1
    if warnings:
        print(
            f"ALL {passed} CHECKS PASSED, {warnings} warning(s).\n"
            "Warnings are states that are valid midway through a write procedure. "
            "If your run is finished, they are real defects — re-run with --strict."
        )
        return 0
    print(f"ALL {passed} CHECKS PASSED")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """What is written, what has gone stale, and why.

    The `why` is the part v1 could not answer: a stored status says an artefact is
    stale, a derived one says which input moved.
    """
    slugs = _each_slug(args)
    if not slugs:
        print(f"No courses in {settings.load().courses_dir}", file=sys.stderr)
        return USAGE_ERROR

    dirty = False
    for slug in slugs:
        manifest = store.read_manifest_if_present(slug)
        if manifest is None:
            print(f"{slug}: no course.yaml")
            dirty = True
            continue

        verdicts = store.classify(slug, manifest)
        counts = {"current": 0, "stale": 0, "missing": 0}
        for verdict in verdicts.values():
            counts[verdict.status] += 1

        print(f"\n{slug}  [{store.course_status_of(store.project_statuses(slug, manifest))}]")
        print(
            f"  {counts['current']} current, {counts['stale']} stale, "
            f"{counts['missing']} missing"
        )
        for path, verdict in sorted(verdicts.items()):
            if verdict.status == "stale":
                dirty = True
                print(f"  stale    {path}  <- {', '.join(verdict.causes)}")
            elif verdict.edited:
                print(f"  edited   {path}  (changed outside this pipeline)")

        blocked = store.first_unmet(slug, manifest, store.GATE_ORDER)
        print(f"  gates    {blocked}" if blocked else "  gates    design and plan approved")

    return 1 if dirty else 0


def cmd_adopt(args: argparse.Namespace) -> int:
    """Declare the tree consistent as it stands.

    For a course this pipeline did not write, or one edited by hand on purpose.
    """
    from datetime import date

    slugs = _each_slug(args)
    for slug in slugs:
        manifest = store.read_manifest_if_present(slug)
        if manifest is None:
            print(f"No such course: {slug}", file=sys.stderr)
            return USAGE_ERROR
        store.adopt(slug, manifest, when=date.today().isoformat())
        print(f"{slug}: recorded as consistent")
    return 0


def cmd_graph(args: argparse.Namespace) -> int:
    """The compiled topology.

    In v1 the stage order was a paragraph in an agent's instructions that a model had
    to read correctly every time. Being able to print it, from the thing that actually
    runs, is the difference.

    Two formats, and the difference between them is not cosmetic.

    `text` renders the **declared** structure -- the edges and branches this pipeline
    asked for. `mermaid` renders LangGraph's drawing of the *compiled* graph, which
    additionally shows `gather` depending on everything still pending, because that is
    how `defer=True` is drawn. Those extra arrows are real scheduling and are not
    declared edges, so a reader checking the specification wants `text` and a reader
    checking the runtime wants `mermaid`.

    `draw_ascii()` is not offered: it needs grandalf, and grandalf's edge router
    raises on this graph's two self-loops (the module planner and the repair round).
    """
    from stay.graph.build import build_graph

    builder = build_graph()

    if args.format == "mermaid":
        print(builder.compile().get_graph().draw_mermaid())
        return 0

    outgoing: dict[str, list[tuple[str, str]]] = {}
    for source, target in builder.edges:
        outgoing.setdefault(source, []).append((target, ""))
    for source, branches in builder.branches.items():
        for branch in branches.values():
            for label, target in (branch.ends or {}).items():
                outgoing.setdefault(source, []).append((target, label))

    seen: set[str] = set()
    order: list[str] = []

    def walk(node: str) -> None:
        """Depth-first from START, so the printout reads in run order."""
        if node in seen:
            return
        seen.add(node)
        order.append(node)
        for target, _ in outgoing.get(node, []):
            walk(target)

    walk("__start__")
    order += sorted(set(outgoing) - seen)

    for node in order:
        edges = outgoing.get(node, [])
        if not edges:
            continue
        print(node)
        for target, label in edges:
            suffix = f"  [{label}]" if label else ""
            loop = "   (self-loop)" if target == node else ""
            print(f"    -> {target}{suffix}{loop}")
    return 0


# ------------------------------------------------------------------- the pipeline


def _report(state: dict) -> int:
    """Turn a finished or suspended run into an exit code and a sentence."""
    if state.get("blocked"):
        print(f"\nblocked: {state['blocked']}", file=sys.stderr)
        return 1
    if state.get("verdict"):
        print(f"\n{state['verdict']}")
        return 1
    for note in state.get("notes") or []:
        print(f"  note  {note}")
    defects = state.get("defects", 0)
    print(f"\n{defects} defect{'' if defects == 1 else 's'}")
    return 0


def _print_interrupt(payload: dict) -> None:
    print(f"\n── {payload.get('gate', 'input')} gate " + "─" * 40)
    if payload.get("summary"):
        print(payload["summary"])
    if payload.get("question"):
        print(payload["question"])
    for defect in payload.get("defects") or []:
        print(f"  [{defect['code']}] {defect['message']}")


async def _drive(payload, slug: str, phase: str = "run") -> int:
    """Run until the graph finishes or asks something, then say which happened.

    A suspended run exits 0. A gate waiting is not a failure -- it is the pipeline
    doing what it was built to do, and the shell should not treat it as an error.

    The trace id is minted *before* the run so the validator scores, which are computed
    after it, can still be attached to it. Note there is no `if tracing:` here: with
    tracing off, `new_trace_id` returns None and `callbacks` returns an empty list,
    which LangGraph accepts. The degradation path is the same path.
    """
    from stay.graph.checkpoint import compiled, invoke
    from stay.observability import scores, tracing

    trace_id = tracing.new_trace_id(slug)

    with tracing.run_context(slug, phase):
        async with compiled() as graph:
            state = await invoke(graph, payload, slug, callbacks=tracing.callbacks(trace_id))
            snapshot = await graph.aget_state({"configurable": {"thread_id": slug}})
            suspended = bool(snapshot.interrupts)
            if suspended:
                interrupt_value = snapshot.interrupts[0].value

    # Outside the trace context: the scores are about the run that just finished, and
    # Langfuse joins them by id rather than by being inside the span.
    if store.course_dir(slug).is_dir():
        report = validate_course(store.course_dir(slug))
        scores.push_validation_scores(report, trace_id=trace_id, slug=slug)
    scores.push_run_scores(state, trace_id=trace_id)
    tracing.flush()

    if suspended:
        _print_interrupt(interrupt_value)
        print(f"\nsuspended. answer with:  course resume {slug} --approved true")
        return 0
    return _report(state)


def cmd_new(args: argparse.Namespace) -> int:
    """Start a course. Suspends at whatever it cannot infer.

    `--topic` is the one flag that cannot be answered by an interrupt, because it is
    what names the thread: a course has to be called something before it can ask you
    anything. Everything else the graph will stop and ask for.
    """
    import asyncio

    from stay.guardrails.moderation import BriefRejected

    slug = args.slug or store.slugify(args.topic)
    brief = {
        "topic": args.topic,
        "audience": args.audience,
        "experience": args.experience,
        "time_available": args.time,
        "industry": args.industry,
        "language": args.language,
    }
    payload = {
        "slug": slug,
        "phase": "build" if args.build else "new",
        "brief": {k: v for k, v in brief.items() if v},
        "auto_approve": bool(args.yes),
    }
    print(f"{slug}")
    try:
        return asyncio.run(_drive(payload, slug, payload["phase"]))
    except BriefRejected as exc:
        print(f"\nbrief rejected: {exc}", file=sys.stderr)
        return 1


def cmd_plan(args: argparse.Namespace) -> int:
    """Plan every lesson. Refuses if the design gate is not met.

    Enters the graph at `require_design` rather than at the top, because the design
    stages have already run -- and the guard, not the gate node, is what enforces the
    approval on that entry.
    """
    import asyncio

    payload = {"slug": args.slug, "phase": "plan", "auto_approve": bool(args.yes)}
    return asyncio.run(_drive(payload, args.slug))


def cmd_write(args: argparse.Namespace) -> int:
    """Run the wave. Refuses if either gate is unmet.

    Enters at `require_gates`, which reads the ledger rather than the run -- so a course
    approved on a previous invocation writes, and one whose curriculum was edited since
    does not.
    """
    import asyncio

    return asyncio.run(_drive({"slug": args.slug, "phase": "write"}, args.slug, "write"))


def cmd_repair(args: argparse.Namespace) -> int:
    """Run the bounded repair loop on its own, against a course already written."""
    import asyncio

    return asyncio.run(_drive({"slug": args.slug, "phase": "repair"}, args.slug, "repair"))


def cmd_resume(args: argparse.Namespace) -> int:
    """Answer whatever a suspended thread is waiting for.

    v2 needed the workflow looked up from a run id, because a run id does not say which
    workflow owns it. Here the thread is the slug, so there is nothing to look up -- and
    if the thread is not waiting, saying so is more useful than silently starting a new
    run, which is what a wrong id did in v2.
    """
    import asyncio

    from langgraph.types import Command

    async def go() -> int:
        from stay.graph.checkpoint import compiled

        config = {"configurable": {"thread_id": args.slug}}
        async with compiled() as graph:
            snapshot = await graph.aget_state(config)
            if not snapshot.interrupts:
                nxt = ", ".join(snapshot.next) if snapshot.next else "nothing"
                print(f"{args.slug} is not waiting for anything (next: {nxt})", file=sys.stderr)
                return USAGE_ERROR

            payload = snapshot.interrupts[0].value
            answer = _answer_for(args, payload)
            if answer is None:
                return USAGE_ERROR

        return await _drive(Command(resume=answer), args.slug, "resume")

    return asyncio.run(go())


def _answer_for(args: argparse.Namespace, payload: dict) -> dict | None:
    """Take the answer from flags, or ask at the terminal.

    v1's gates were a question in a chat and v2's were a flag on a second process. One
    graph gets both: `--approved` answers it unattended, and a bare `course resume` on
    a terminal prints the summary and asks -- which is the interaction v1 had and v2
    gave up.
    """
    if payload.get("kind") == "brief":
        supplied = {
            field: getattr(args, field, None)
            for field in payload.get("missing", [])
            if getattr(args, field, None)
        }
        if supplied:
            return supplied
        if not sys.stdin.isatty():
            missing = ", ".join(payload.get("missing", []))
            print(f"not a terminal; supply {missing} as flags", file=sys.stderr)
            return None
        _print_interrupt(payload)
        return {field: input(f"  {field}: ").strip() for field in payload.get("missing", [])}

    if args.approved is not None:
        return {"approved": args.approved == "true", "comment": args.comment}
    if not sys.stdin.isatty():
        print("not a terminal; pass --approved true|false", file=sys.stderr)
        return None
    _print_interrupt(payload)
    reply = input("\napprove? [y/N] ").strip().lower()
    comment = input("comment (optional): ").strip()
    return {"approved": reply in {"y", "yes"}, "comment": comment or None}


# ------------------------------------------------------------------------ parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="course", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_: str, fn) -> argparse.ArgumentParser:
        child = sub.add_parser(name, help=help_)
        child.set_defaults(fn=fn)
        return child

    add("list", "every slug under courses/", cmd_list)
    add("models", "which model is behind each role", cmd_models)
    add("settings", "every knob and its current value", cmd_settings)

    validate = add("validate", "every mechanical defect, grouped by file", cmd_validate)
    validate.add_argument("slugs", nargs="*")
    validate.add_argument("--strict", action="store_true", help="treat warnings as failures")
    validate.add_argument("-v", "--verbose", action="store_true", help="print passing checks")

    status = add("status", "what is written, what is stale, and why", cmd_status)
    status.add_argument("slugs", nargs="*")

    adopt = add("adopt", "declare the tree consistent as it stands", cmd_adopt)
    adopt.add_argument("slugs", nargs="*")

    graph = add("graph", "the compiled pipeline topology", cmd_graph)
    graph.add_argument("--format", choices=["text", "mermaid"], default="text")

    new = add("new", "start a course from a topic", cmd_new)
    new.add_argument("--topic", required=True, help="names the course, and the thread")
    new.add_argument("--audience", help="who it is for, in your words")
    new.add_argument("--experience", choices=["beginner", "intermediate", "advanced"])
    new.add_argument("--time", help='e.g. "2 hours total, 30 minute sessions"')
    new.add_argument("--industry", default="general")
    new.add_argument("--language", default="en")
    new.add_argument("--slug", help="override the derived slug")
    new.add_argument("--yes", action="store_true", help="answer both gates as approved")
    new.add_argument(
        "--build",
        action="store_true",
        help="carry straight on past the gates instead of stopping (implies you will pass --yes)",
    )

    plan = add("plan", "plan every lesson, then stop at the plan gate", cmd_plan)
    plan.add_argument("slug")
    plan.add_argument("--yes", action="store_true", help="answer the gate as approved")

    write = add("write", "write every lesson and the capstone", cmd_write)
    write.add_argument("slug")

    repair = add("repair", "hand every fixable defect back to the stage that wrote it", cmd_repair)
    repair.add_argument("slug")

    build = add("build", "the whole pipeline, end to end, unattended", cmd_new)
    build.add_argument("--topic", required=True)
    build.add_argument("--audience", required=True)
    build.add_argument("--experience", required=True,
                       choices=["beginner", "intermediate", "advanced"])
    build.add_argument("--time", required=True)
    build.add_argument("--industry", default="general")
    build.add_argument("--language", default="en")
    build.add_argument("--slug")
    build.set_defaults(yes=True, build=True)

    resume = add("resume", "answer whatever a suspended run is waiting for", cmd_resume)
    resume.add_argument("slug")
    resume.add_argument("--approved", choices=["true", "false"])
    resume.add_argument("--comment")
    resume.add_argument("--audience")
    resume.add_argument("--experience", choices=["beginner", "intermediate", "advanced"])
    resume.add_argument("--time_available", "--time", dest="time_available")
    resume.add_argument("--topic")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except BrokenPipeError:
        # `course validate | head` is a reasonable thing to type.
        return 0
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
