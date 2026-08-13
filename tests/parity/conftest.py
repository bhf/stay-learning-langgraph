"""Fixtures for running v1's validator and this one over the same course.

Two decisions make this harness trustworthy, and both are easy to get wrong.

**The reference is vendored, not invoked.** `reference/validate_v1.py` is a frozen
copy of v1's validator, sha-identical to the source it came from. Shelling out to the
sibling checkout would make the test measure whatever that repo happens to contain
today, which is a moving target rather than a contract.

**It is imported and called, not run as a subprocess.** `Report.failures` is already a
`list[str]` of exactly `f"[{code}] {message}"`, which is exactly what `Defect.parity_key`
produces, so comparing the two needs no output parsing and cannot be broken by a change
to either program's printing.

**The harness chdirs into the workspace.** v1's `BLOOM_VERB_DATA` is a *cwd-relative*
path and `load_bloom_verbs()` silently falls back to a six-word banned list when the
file is absent -- which would disable the Bloom verb check and quietly drop the pass
count from 1505 without failing anything. The workspace holds symlinks to the same
data files this package ships, so both programs read identical bytes.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WORKSPACE = REPO / "tests" / "parity" / "workspace"
REFERENCE = REPO / "tests" / "parity" / "reference" / "validate_v1.py"
FIXTURE = "courses/how-http-requests-travel"

#: Measured against the vendored reference on 2026-08-13. Tier 0 asserts these have
#: not moved, so every other tier is comparing against a number someone checked.
V1_FAILURES = 12
V1_WARNINGS = 0
V1_PASSED = 1505

#: The five defects v1 reports and this port deliberately does not, all one bug:
#: v1 sorted glossary terms with a bare `sorted()`, which is code-point ordered, so
#: every capitalised term sorted ahead of every lowercase one and a correctly ordered
#: glossary failed. See `stay.constants.GLOSSARY_SORT_CASEFOLD`.
#:
#: Enumerated rather than filtered by code on purpose. A predicate like "drop any
#: `glo` defect" would also hide a genuine future glossary regression; a literal list
#: cannot. If the casefold fix is ever reverted these five come back and Tier 1 fails,
#: which is the correct outcome in both directions.
KNOWN_V1_BUGS = frozenset(
    {
        "[glo] glossary sorted alphabetically",
        "[16] glossary fragment sorted alphabetically [m01-l01]",
        "[16] glossary fragment sorted alphabetically [m01-l02]",
        "[16] glossary fragment sorted alphabetically [m01-l03]",
        "[16] glossary fragment sorted alphabetically [m02-l01]",
    }
)


@pytest.fixture(scope="session")
def v1():
    """The vendored reference validator, imported as a module."""
    spec = importlib.util.spec_from_file_location("validate_v1", REFERENCE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["validate_v1"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def in_workspace(monkeypatch):
    """Run with the fixture workspace as the working directory.

    Required by v1 (see the module docstring) and harmless for the port, which
    resolves its data files from the installed package.
    """
    monkeypatch.chdir(WORKSPACE)
    return WORKSPACE


@pytest.fixture
def reference_run(v1, in_workspace):
    """Run v1 over the fixture and hand back its report.

    v1 prints as it checks, because it was built to be read by an agent through a
    hook. Swallowed here rather than captured: what this harness compares is the
    report object, and letting 1500 PASS lines through would bury the assertion
    output that matters when a tier fails.
    """

    def run(strict: bool = False):
        report = v1.Report(verbose=False, strict=strict)
        with contextlib.redirect_stdout(io.StringIO()):
            v1.validate_course(FIXTURE, report)
        return report

    return run
