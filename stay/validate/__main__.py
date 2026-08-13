"""`python -m stay.validate` -- v1's command line, v1's exit codes.

Why this file exists separately from the library: the exit codes are an interface.
v1's validation hook read them (0 = clean, 1 = failures, 2 = could not run), and 2
specifically means *the checker could not run* rather than *the course is wrong*,
which is the distinction that stops a missing dependency being reported as a defect
in someone's lesson. Ported from `validate.py:1606-1670`.
"""

from __future__ import annotations

import argparse
import os
import sys

from stay.validate import validate_course


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate course state files.")
    parser.add_argument("paths", nargs="*", help="course directories (default: courses/*)")
    parser.add_argument("-v", "--verbose", action="store_true", help="print passing checks too")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat transient checks as failures; use at the end of a run, not per write",
    )
    args = parser.parse_args(argv)

    roots = args.paths
    if not roots:
        if not os.path.isdir("courses"):
            sys.stderr.write("No courses/ directory here. Pass a course path explicitly.\n")
            return 2
        roots = sorted(
            os.path.join("courses", d)
            for d in os.listdir("courses")
            if os.path.isdir(os.path.join("courses", d))
        )
    if not roots:
        sys.stderr.write("No courses found.\n")
        return 2

    failures: list[str] = []
    warnings: list[str] = []
    passed = 0
    for root in roots:
        root = root.rstrip("/")
        # Lesson and module ids are only unique within a course, so the scope prefix
        # goes on only when more than one course is in scope.
        scope = os.path.basename(root) if len(roots) > 1 else ""
        print(f"\n{root}")
        report = validate_course(
            root, strict=args.strict, verbose=args.verbose, quiet=False, scope=scope
        )
        failures += [d.parity_key for d in report.failures()]
        warnings += [d.parity_key for d in report.warnings()]
        passed += report.passed
        for text in report.notes:
            print(f"  NOTE  {text}")

    print()
    if failures:
        print(f"{len(failures)} FAILED, {passed} passed")
        return 1
    if warnings:
        print(
            f"ALL {passed} CHECKS PASSED, {len(warnings)} warning(s).\n"
            "Warnings are states that are valid midway through a write procedure. "
            "If your run is finished, they are real defects — re-run with --strict."
        )
        return 0
    print(f"ALL {passed} CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
