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
        for note in report.notes:
            print(f"  NOTE  {note}")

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
