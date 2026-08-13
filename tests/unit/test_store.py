"""The store, exercised against a real course.

Two things are being proved here, and they are the two v1 and v2 each got half of:

- **Staleness is a question, not a claim.** v1 stored the answer and made every agent
  keep it honest; the tests below rewrite files and ask.
- **An approval is about specific bytes.** Editing a covered file after approving it
  must retire the approval, which is the case a checkpoint cannot express.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from stay import store

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "parity"
    / "workspace"
    / "courses"
    / "how-http-requests-travel"
)
SLUG = "how-http-requests-travel"
WHEN = "2026-08-13"


@pytest.fixture
def course(tmp_path, monkeypatch):
    """A throwaway copy of the fixture course, with COURSES_DIR pointed at it."""
    root = tmp_path / "courses"
    shutil.copytree(SOURCE, root / SLUG)
    monkeypatch.setenv("COURSES_DIR", str(root))
    return root / SLUG


# --- loading -----------------------------------------------------------------


def test_load_course_reads_every_artefact(course):
    loaded = store.load_course(SLUG)
    assert loaded is not None
    assert loaded.problems == []
    assert loaded.audience and loaded.curriculum and loaded.outcomes
    assert loaded.assessment and loaded.project and loaded.glossary
    assert len(loaded.lessons) == 4
    for lesson in loaded.lessons:
        assert lesson.plan and lesson.exercises and lesson.quiz and lesson.glossary
        assert lesson.content


def test_missing_course_is_none_not_an_error(course):
    assert store.load_course("no-such-course") is None


def test_one_broken_artefact_does_not_take_down_the_tree(course):
    """The property that makes `extra="forbid"` safe to have on at all."""
    (course / "audience.yaml").write_text("learner_profile: not-a-mapping\n", encoding="utf-8")
    loaded = store.load_course(SLUG)
    assert loaded is not None
    assert loaded.audience is None
    assert [p.path for p in loaded.problems] == ["audience.yaml"]
    # Everything else still loaded.
    assert loaded.curriculum is not None
    assert len(loaded.lessons) == 4


def test_unparseable_yaml_is_a_problem_not_a_crash(course):
    (course / "outcomes.yaml").write_text("lessons: [\n", encoding="utf-8")
    loaded = store.load_course(SLUG)
    assert loaded is not None
    assert loaded.outcomes is None
    assert loaded.problems


def test_paths_cannot_escape_the_course_directory(course):
    """`path` fields are data, and a hand-edited manifest is expected."""
    with pytest.raises(ValueError, match="escapes"):
        store.resolve(SLUG, "../../etc/passwd")


# --- derived staleness -------------------------------------------------------


def test_a_course_with_no_ledger_reads_as_current(course):
    """Courses authored by v1 or v2 load without a migration step."""
    manifest = store.read_manifest(SLUG)
    verdicts = store.classify(SLUG, manifest)
    assert {v.status for v in verdicts.values()} == {"current"}


def test_editing_an_input_makes_its_dependants_stale(course):
    manifest = store.read_manifest(SLUG)
    store.adopt(SLUG, manifest, when=WHEN)

    (course / "curriculum.yaml").write_text(
        (course / "curriculum.yaml").read_text(encoding="utf-8") + "\n# touched\n",
        encoding="utf-8",
    )

    verdicts = store.classify(SLUG, manifest)
    assert verdicts["outcomes.yaml"].status == "stale"
    assert verdicts["outcomes.yaml"].causes == ("curriculum.yaml",)
    # Direct inputs only: assessment depends on outcomes, whose bytes have not moved.
    assert verdicts["assessment.yaml"].status == "current"
    assert verdicts["curriculum.yaml"].edited is True


def test_a_regeneration_that_reproduces_its_input_stops_the_cascade(course):
    """The over-cascade v1's static table could not express.

    v1 marked every lesson stale whenever the curriculum was rewritten, even when the
    outcomes came back byte-identical. Here the question is asked of the bytes.
    """
    manifest = store.read_manifest(SLUG)
    store.adopt(SLUG, manifest, when=WHEN)

    original = (course / "curriculum.yaml").read_text(encoding="utf-8")
    (course / "curriculum.yaml").write_text(original + "\n# touched\n", encoding="utf-8")
    assert store.classify(SLUG, manifest)["outcomes.yaml"].status == "stale"

    (course / "curriculum.yaml").write_text(original, encoding="utf-8")
    assert store.classify(SLUG, manifest)["outcomes.yaml"].status == "current"


def test_deleting_a_file_makes_it_missing_and_its_dependants_stale(course):
    manifest = store.read_manifest(SLUG)
    store.adopt(SLUG, manifest, when=WHEN)
    (course / "curriculum.yaml").unlink()

    verdicts = store.classify(SLUG, manifest)
    assert verdicts["curriculum.yaml"].status == "missing"
    assert verdicts["outcomes.yaml"].status == "stale"


def test_the_capstone_depends_on_every_plan(course):
    """It marks in the vocabulary the plans settle, so a plan edit can strand a rubric."""
    manifest = store.read_manifest(SLUG)
    graph = store.dependency_graph(manifest)
    plans = [le.plan.path for le in manifest.lessons()]
    assert set(plans) <= set(graph["project.yaml"])


def test_a_corrupt_ledger_is_a_lost_cache_not_a_lost_course(course):
    (course / ".state").mkdir(exist_ok=True)
    (course / store.HASHES_PATH).write_text("{not json", encoding="utf-8")
    verdicts = store.classify(SLUG, store.read_manifest(SLUG))
    assert {v.status for v in verdicts.values()} == {"current"}


def test_statuses_project_into_the_manifest(course):
    manifest = store.read_manifest(SLUG)
    store.adopt(SLUG, manifest, when=WHEN)
    (course / "curriculum.yaml").write_text("modules: []\n", encoding="utf-8")

    projected = store.project_statuses(SLUG, manifest)
    assert projected.artefacts["outcomes"].status == "stale"
    # The shape is untouched, so the viewer neither knows nor cares.
    assert store.dump_manifest(projected).startswith("schema_version: 1\n")


def test_course_status_reflects_what_is_written(course):
    manifest = store.project_statuses(SLUG, store.read_manifest(SLUG))
    assert manifest.course.status == "authored"


# --- gates -------------------------------------------------------------------


def test_an_unanswered_gate_is_unmet(course):
    manifest = store.read_manifest(SLUG)
    assert not store.check_gate(SLUG, manifest, "design").met
    assert "has not been answered" in store.first_unmet(SLUG, manifest, ("design",))


def test_an_approved_gate_is_met(course):
    manifest = store.read_manifest(SLUG)
    store.record_gate(SLUG, manifest, "design", approved=True, when=WHEN)
    assert store.check_gate(SLUG, manifest, "design").met
    assert store.first_unmet(SLUG, manifest, ("design",)) is None


def test_a_declined_gate_is_unmet(course):
    manifest = store.read_manifest(SLUG)
    store.record_gate(SLUG, manifest, "design", approved=False, when=WHEN)
    assert "declined" in store.check_gate(SLUG, manifest, "design").reason


def test_editing_a_covered_file_retires_the_approval(course):
    """The case worth having the ledger for.

    Approving a curriculum and then editing it by hand must not leave the approval
    behind to wave the edit through.
    """
    manifest = store.read_manifest(SLUG)
    store.record_gate(SLUG, manifest, "design", approved=True, when=WHEN)
    assert store.check_gate(SLUG, manifest, "design").met

    (course / "curriculum.yaml").write_text(
        (course / "curriculum.yaml").read_text(encoding="utf-8") + "\n# edited\n",
        encoding="utf-8",
    )

    result = store.check_gate(SLUG, manifest, "design")
    assert not result.met
    assert result.moved == ("curriculum.yaml",)
    assert "changed afterwards" in result.reason


def test_editing_an_uncovered_file_leaves_the_approval_alone(course):
    """The design gate is not a statement about the lesson prose."""
    manifest = store.read_manifest(SLUG)
    store.record_gate(SLUG, manifest, "design", approved=True, when=WHEN)
    content = course / manifest.lessons()[0].content.path
    content.write_text(content.read_text(encoding="utf-8") + "\n\nEdited.\n", encoding="utf-8")
    assert store.check_gate(SLUG, manifest, "design").met


def test_the_plan_gate_covers_the_plans_and_the_design_artefacts(course):
    manifest = store.read_manifest(SLUG)
    covered = set(store.covered_by(manifest, "plan"))
    assert "curriculum.yaml" in covered
    assert {le.plan.path for le in manifest.lessons()} <= covered


def test_first_unmet_reports_the_earliest_gate(course):
    """Naming the plan gate when the design gate is also unmet sends you to the wrong place."""
    manifest = store.read_manifest(SLUG)
    reason = store.first_unmet(SLUG, manifest, store.GATE_ORDER)
    assert "design gate" in reason


def test_an_unreadable_gate_file_means_consent_was_not_given(course):
    """Unlike the hash ledger, this must not fail open."""
    (course / ".state").mkdir(exist_ok=True)
    (course / store.GATES_PATH).write_text("{not json", encoding="utf-8")
    assert not store.check_gate(SLUG, store.read_manifest(SLUG), "design").met


def test_gates_survive_a_read_write_round_trip(course):
    manifest = store.read_manifest(SLUG)
    store.record_gate(SLUG, manifest, "design", approved=True, when=WHEN, comment="looks right")
    assert store.read_gates(SLUG)["design"].comment == "looks right"


# --- scaffolding -------------------------------------------------------------


def test_rebuilding_the_skeleton_does_not_move_a_single_file(course):
    """Re-running the curriculum designer must not rename the course.

    A slug is a filename. Deriving one from the title on every rebuild turns a
    two-line curriculum edit into a whole-tree diff and orphans every artefact the
    hash ledger recorded. So an existing slug wins.
    """
    loaded = store.load_course(SLUG)
    assert loaded is not None and loaded.curriculum is not None
    built = store.skeleton_from_curriculum(loaded.curriculum, loaded.manifest)

    got = [(le.id, le.plan.path) for module in built for le in module.lessons]
    want = [(le.id, le.plan.path) for le in loaded.manifest.lessons()]
    assert got == want


def test_a_slug_is_not_merely_a_slugified_title(course):
    """The fixture proves it, which is why the test above needs `existing` at all.

    "What TLS proves and what it leaves visible" is filed under `l03-what-tls-proves`,
    because a filename that is a whole sentence is a filename nobody can read. Whoever
    wrote the course shortened it, and that decision has to survive.
    """
    loaded = store.load_course(SLUG)
    assert loaded is not None and loaded.curriculum is not None
    titles = {le.id: le.title for m in loaded.curriculum.modules for le in m.lessons}
    slugs = {le.id: le.slug for le in loaded.manifest.lessons()}
    assert any(store.slugify(titles[lid]) != slug for lid, slug in slugs.items())


def test_a_new_course_derives_slugs_from_titles(course):
    """With nothing to preserve, `slugify` is the fallback."""
    loaded = store.load_course(SLUG)
    assert loaded is not None and loaded.curriculum is not None
    built = store.skeleton_from_curriculum(loaded.curriculum)
    first = built[0].lessons[0]
    title = loaded.curriculum.modules[0].lessons[0].title
    assert first.slug == store.slugify(title)


def test_a_lesson_added_to_an_existing_module_gets_a_derived_slug(course):
    """The mixed case: keep what exists, derive what does not."""
    loaded = store.load_course(SLUG)
    assert loaded is not None and loaded.curriculum is not None
    curriculum = loaded.curriculum.model_copy(deep=True)
    module = curriculum.modules[0]
    added = module.lessons[0].model_copy(
        update={"id": "m01-l09", "title": "A Newly Added Lesson"}
    )
    module.lessons.append(added)

    built = store.skeleton_from_curriculum(curriculum, loaded.manifest)
    by_id = {le.id: le for m in built for le in m.lessons}
    assert by_id["m01-l09"].slug == "a-newly-added-lesson"
    # And nothing else moved.
    assert by_id["m01-l03"].plan.path == loaded.manifest.lesson("m01-l03").plan.path


def test_a_blank_manifest_lists_every_artefact_as_missing():
    manifest = store.blank_manifest("x", "X", today=WHEN)
    assert manifest.modules == []
    assert {ref.status for ref in manifest.artefacts.values()} == {"missing"}
