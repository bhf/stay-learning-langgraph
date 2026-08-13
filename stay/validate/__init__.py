"""The deterministic half of the pipeline.

Why this file exists: the rules have two callers with incompatible needs. A graph
node wants a value it can branch on and must not print; a CLI wants v1's output
format and v1's exit codes. `validate_course` is the first, `stay.validate.__main__`
is the second, and neither is built on top of the other's assumptions.

The rules themselves live in `rules.py` and are a near-verbatim port of v1's
`validate.py`; see that module's docstring for what was and was not changed.
"""

from __future__ import annotations

import os
from pathlib import Path

from stay.constants import BLOOM_VERB_DATA
from stay.validate.defect import (
    OWNER_BY_CODE,
    REPAIRABLE,
    Defect,
    Owner,
    Report,
    group_by_owner,
)
from stay.validate.rules import CourseFileError, scan_parseable
from stay.validate.rules import validate_course as _validate_course

__all__ = [
    "OWNER_BY_CODE",
    "REPAIRABLE",
    "CourseFileError",
    "Defect",
    "Owner",
    "Report",
    "group_by_owner",
    "scan_parseable",
    "validate_course",
]

# v1 resolved this relative to the working directory and fell back to a six-word
# banned list when it was absent, which silently disabled the Bloom verb check. It
# ships in the package now, so absence means a broken install and should say so
# here rather than as a mysteriously lower pass count later.
assert BLOOM_VERB_DATA.is_file(), (
    f"{BLOOM_VERB_DATA} is missing from the installed package. The Bloom verb check "
    "cannot run without it and would silently pass."
)


def validate_course(
    root: str | os.PathLike[str],
    *,
    strict: bool = False,
    verbose: bool = False,
    quiet: bool = True,
    scope: str = "",
) -> Report:
    """Run every mechanical rule over one course directory.

    `quiet` defaults to True, which is the opposite of v1's behaviour and the whole
    reason this wrapper exists: v1 printed as it checked because it ran from a hook
    where stdout *was* the return value. Called from a graph node, printing 1500
    lines into a superstep is not diagnostics, it is noise. The CLI passes
    `quiet=False` to get v1's stream back.

    Unhandled exceptions become a defect against this course rather than a
    traceback, for v1's reason: the validator's output is read by an agent, and a
    crash reads as "something is wrong with your edit" rather than "the checker
    broke".
    """
    report = Report(verbose=verbose, strict=strict, quiet=quiet, scope=scope)
    root = str(Path(root)).rstrip("/")
    try:
        _validate_course(root, report)
    except CourseFileError as exc:
        report.check(False, "yml", f"{exc.path} {exc.detail}")
    except Exception as exc:
        report.check(
            False,
            "err",
            f"the validator stopped on {root}: {type(exc).__name__}: {exc}",
        )
    return report
