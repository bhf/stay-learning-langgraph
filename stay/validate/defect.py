"""What a failed check is, and who has to fix it.

Why this file exists: the two predecessors each carried half of the answer.

v1's `Report` had a **severity** axis and no routing. `check(ok, code, message,
transient=False)` returned its boolean so a rule could guard the next rule on the
same line, and `transient` meant "legitimately false midway through a write
procedure" -- a warning by default, promoted to a failure by `--strict`. That
mattered because v1's validator ran from a `PostToolUse` hook, at moments nobody
chose, so a half-written course was the normal case rather than the exception.

v2's `Defect` had **routing** and no severity. Every defect names an `owner`, the
stage that can fix it, which is what a repair loop needs to hand a defect back to
the agent that wrote the file. v2 dropped severity on the grounds that its checks
run at step boundaries, so a check whose inputs are absent simply does not run.

We need both, and for reasons neither predecessor's argument covers on its own. A
LangGraph run does validate at step boundaries, so v2's argument holds -- but a
*partial course* is still the normal state during a run: the design gate validates
before a single lesson is planned. And the repair loop needs somewhere to send each
defect. So severity is about *when* the check ran, and owner is about *who* answers
for it; they are orthogonal, and collapsing either one loses information the other
cannot supply.

One correction to v2 worth recording. `defect.ts` documents `owner` as "the stage
that can fix a defect. The repair loop routes on this." It does not: `repair.ts`
routes by matching `defect.artefact` against the paths of each lesson job, and
never reads `owner` at all. The field was decorative. Here it is load-bearing --
`Owner` is what `stay/graph/nodes/repair.py` dispatches on -- because a path string
tells you which file changed and only the owner tells you which prompt to re-run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Owner(StrEnum):
    """The stage that can fix a defect.

    `PIPELINE` is the one that is not an agent: a defect the orchestration owns,
    such as a manifest that disagrees with the disk or a glossary merged wrong.
    Nothing can be handed back to a model to fix, so it is reported and stops there.
    """

    AUDIENCE = "audience"
    CURRICULUM = "curriculum"
    OUTCOMES = "outcomes"
    ASSESSMENT = "assessment"
    PROJECT = "project"
    PLAN = "plan"
    CONTENT = "content"
    EXERCISES = "exercises"
    QUIZ = "quiz"
    GLOSSARY = "glossary"
    PIPELINE = "pipeline"


#: Only these four are repairable. A defect in the audience, the curriculum, the
#: outcomes, the assessment or a lesson plan is reported and never auto-fixed,
#: because those were approved at a gate and everything downstream was written
#: against what they said. Silently editing one turns an approval into a signature
#: on a document that has since changed. Ported from `repair.ts:33-46`.
REPAIRABLE: frozenset[Owner] = frozenset(
    {Owner.CONTENT, Owner.EXERCISES, Owner.QUIZ, Owner.PROJECT}
)


#: v1's defect codes, mapped to the stage that answers for them.
#:
#: The precision here is deliberately uneven, and the reason is worth stating rather
#: than hiding. What the repair loop dispatches on is the four `REPAIRABLE` owners,
#: and those four are exactly the ones a code determines unambiguously: `md` is
#: lesson prose, `ex`/`task` are exercises, `qz` is a quiz, `prj` is the capstone.
#: Every rule carrying one of those codes lives in one artefact and one prompt wrote
#: it, so routing is exact where routing has consequences.
#:
#: The rest -- the numbered invariant codes especially -- span artefacts: `1` is
#: `schema_version` in whichever file is being read, `id` is an id format in any of
#: six. Those resolve to a non-repairable owner, which is correct in the only sense
#: that matters: nothing will be handed to a model on the strength of them. They are
#: grouped for a person reading a defect list, and `PIPELINE` is the honest answer
#: when a code cannot name one stage.
OWNER_BY_CODE: dict[str, Owner] = {
    # --- repairable: exact, and load-bearing -----------------------------------
    "md": Owner.CONTENT,
    "ex": Owner.EXERCISES,
    "qz": Owner.QUIZ,
    "prj": Owner.PROJECT,
    # --- gated artefacts: reported, never auto-fixed ---------------------------
    "aud": Owner.AUDIENCE,
    "out": Owner.OUTCOMES,
    "asm": Owner.ASSESSMENT,
    "sec": Owner.PLAN,
    "cnt": Owner.PLAN,
    "exm": Owner.PLAN,
    "dgm": Owner.PLAN,
    "glo": Owner.GLOSSARY,
    # `ret` and `spc` are retrieval and spacing: a term is defined and never asked
    # `ret` and `spc` both name a term rather than a lesson, and they split on whether
    # the lesson that has to change can be worked out.
    #
    # `ret` is "this term is defined and no exercise or quiz ever asks for it". The
    # glossary's `first_used` names exactly which lesson owns the term, so the lesson
    # is a lookup rather than a judgement -- and the fix is a quiz item, which is a
    # repairable leaf. `_route` resolves it through the glossary; see the note there.
    #
    # `spc` is "this term is never met again after the lesson that introduced it", and
    # the fix lands in some *later* lesson. Which one is a judgement about pacing, not
    # a lookup, and guessing would have the loop rewriting a lesson nobody complained
    # about. Reported and left, which is what both predecessors did with all of these.
    "ret": Owner.QUIZ,
    "spc": Owner.GLOSSARY,
    # --- the orchestration's own -----------------------------------------------
    "sts": Owner.PIPELINE,
    "yml": Owner.PIPELINE,
    # Raised by `stay.validate.validate_course`, not by any rule: the validator
    # itself stopped. Nothing to route anywhere.
    "err": Owner.PIPELINE,
    # `id` is an id format in any of six artefacts, so it names no single stage.
    "id": Owner.PIPELINE,
    # --- v1's numbered invariants ----------------------------------------------
    # These are the cross-artefact rules, and most of them are cross-artefact by
    # definition: `2` is referential integrity between four files, `8` is a manifest
    # path that does not resolve. Nothing spanning two artefacts can be handed to one
    # prompt, so PIPELINE is the accurate answer rather than the lazy one. The two
    # that *are* about a single artefact are mapped to it.
    "1": Owner.PIPELINE,  # schema_version, in whichever file is being read
    "2": Owner.PIPELINE,  # referential integrity across artefacts
    "3": Owner.PIPELINE,  # curriculum and manifest disagree
    "4": Owner.PLAN,  # every outcome covered by a section
    "5": Owner.PLAN,  # non-exempt sections cover an outcome
    "6": Owner.PIPELINE,  # time and terminology budgets, summed across files
    "7": Owner.CURRICULUM,  # depends_on points backwards only
    "8": Owner.PIPELINE,  # a manifest path that does not resolve
    "15": Owner.PLAN,  # a term introduced by two plans
    "16": Owner.GLOSSARY,  # a lesson's glossary fragment
    "files": Owner.PIPELINE,  # the manifest disagrees with the disk
}


@dataclass(frozen=True, slots=True)
class Defect:
    """One rule, failed.

    `code` and `message` are v1's, verbatim, because they are the parity contract:
    `tests/parity/` compares on `parity_key` and any rewording is a divergence.
    """

    code: str
    message: str
    owner: Owner = Owner.PIPELINE
    #: Course-relative path of the file that has to change. Empty when the defect is
    #: about the course as a whole rather than about one file.
    artefact: str = ""
    #: True when the check can be legitimately false partway through a run, so it
    #: warns unless `--strict` was asked for.
    transient: bool = False

    @property
    def parity_key(self) -> str:
        """Exactly the string v1 appends to `Report.failures`.

        v1 builds `f"[{code}] {message}"` after prefixing the message with its
        scope, and the scope is already folded into `message` here for the same
        reason: lesson and module ids are only unique within a course.
        """
        return f"[{self.code}] {self.message}"

    def __str__(self) -> str:
        return self.parity_key


@dataclass
class Report:
    """Accumulates defects, and decides whether each one blocks.

    Deliberately API-compatible with v1's `Report`: `check()` takes the same four
    positional-or-keyword arguments in the same order, returns the same boolean,
    prints the same three prefixes, and `scope` is prefixed onto the message the
    same way. That compatibility is not nostalgia -- it is what lets 1400 lines of
    ported rule bodies stay byte-identical to the file they came from, which is the
    only way a port this size can be argued to be faithful.

    What is added: `owner`/`artefact` keyword arguments, and `for_()` to bind them
    for a run of checks so each rule body does not have to repeat them.
    """

    verbose: bool = False
    strict: bool = False
    quiet: bool = False
    defects: list[Defect] = field(default_factory=list)
    passed: int = 0
    #: Lesson and module ids are only unique within a course, so a message naming
    #: `m01-l02` is ambiguous once more than one course is in scope.
    scope: str = ""
    #: Free-text notes that are not defects: v1 printed these to stderr.
    notes: list[str] = field(default_factory=list)

    _owner: Owner = Owner.PIPELINE
    _artefact: str = ""
    #: True only on a proxy from `for_()`, so an unbound report falls through to the
    #: code table instead of stamping everything PIPELINE.
    _bound: bool = False

    # ---------------------------------------------------------------- v1 surface

    def check(
        self,
        ok: bool,
        code: str,
        message: str,
        transient: bool = False,
        *,
        owner: Owner | None = None,
        artefact: str | None = None,
    ) -> bool:
        """A transient check can be legitimately false midway through a write procedure,
        so by default it warns. --strict promotes it to a failure for end-of-run checks."""
        if self.scope:
            message = f"{self.scope}: {message}"
        if ok:
            self.passed += 1
            if self.verbose and not self.quiet:
                print(f"  PASS  [{code}] {message}")
            return True

        if owner is None:
            # An explicit owner wins; then a bound one from `for_()`; then the code
            # table. The table is last because it is the least specific of the three,
            # not because it is a fallback for the others being absent.
            owner = self._owner if self._bound else OWNER_BY_CODE.get(code, Owner.PIPELINE)
        defect = Defect(
            code=code,
            message=message,
            owner=owner,
            artefact=artefact if artefact is not None else self._artefact,
            transient=bool(transient),
        )
        self.defects.append(defect)
        if not self.quiet:
            print(f"  {'WARN' if self.warns(defect) else 'FAIL'}  {defect.parity_key}")
        return False

    def note(self, text: str) -> None:
        """Something worth saying that is not a defect.

        Recorded so a graph node can surface it, and printed inline when not quiet so
        the CLI keeps v1's ordering -- a note about skipped checks is only useful
        where the skipped checks would have been.
        """
        self.notes.append(text)
        if not self.quiet:
            print(f"  NOTE  {text}")

    # ------------------------------------------------------------- severity view

    def warns(self, defect: Defect) -> bool:
        """Whether this defect is a warning rather than a failure, right now.

        Severity is a function of the defect and the mode, not a property stamped on
        the defect when it was raised -- so the same run can be reported both ways
        without validating twice, which is what the `--strict` promotion needs.
        """
        return defect.transient and not self.strict

    def failures(self) -> list[Defect]:
        return [d for d in self.defects if not self.warns(d)]

    def warnings(self) -> list[Defect]:
        return [d for d in self.defects if self.warns(d)]

    @property
    def ok(self) -> bool:
        return not self.failures()

    # -------------------------------------------------------------- v2 surface

    def for_(self, owner: Owner, artefact: str = "", scope: str | None = None) -> Report:
        """A view over this report that stamps every defect with an owner and a file.

        Returns a shallow proxy sharing this report's defect list *by reference*, so
        a rule module can bind its owner once and go on calling `check()` in the terse
        one-line-per-rule style the ported bodies use. v2's `Checker.for()` does the
        same thing for the same reason.
        """
        proxy = Report(
            verbose=self.verbose,
            strict=self.strict,
            quiet=self.quiet,
            defects=self.defects,
            scope=self.scope if scope is None else scope,
            notes=self.notes,
        )
        proxy._owner = owner
        proxy._artefact = artefact
        proxy._bound = True
        return proxy

    def merge(self, other: Report) -> None:
        """Fold a proxy's pass count back in. Defects and notes are already shared."""
        self.passed += other.passed


def group_by_owner(defects: list[Defect]) -> dict[Owner, list[Defect]]:
    """Every owner gets an entry, including the ones with nothing wrong.

    A missing key reads as "not measured" and an empty list reads as "measured, and
    clean". Only the second is true, and the difference matters most where these are
    pushed as Langfuse scores.
    """
    grouped: dict[Owner, list[Defect]] = {owner: [] for owner in Owner}
    for defect in defects:
        grouped[defect.owner].append(defect)
    return grouped
