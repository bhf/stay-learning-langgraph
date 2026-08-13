"""The byte-format contract with the viewer and with git.

`courses/<slug>/` is read by the Astro viewer in `web/`, diffed by git, and already
contains courses written by two other pipelines. So the serialiser has one job beyond
being correct: **a file this pipeline did not change must not change.**

That is not tidiness. v1 measured "regenerating one quiz on a 19-file course left 17
files byte-identical" and put it in its README, because it is what makes a course
reviewable -- a diff that touches every file tells you nothing about what was
regenerated. PyYAML gets four things wrong by default, any one of which would reformat
every course on first contact, so the test is against a real file rather than a
hand-written expectation.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from stay.schemas.course import CourseManifest
from stay.store.files import dump_yaml
from stay.store.manifest import dump_manifest, slugify

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "parity"
    / "workspace"
    / "courses"
    / "how-http-requests-travel"
)


def test_manifest_round_trips_byte_identically():
    """Read the fixture manifest, write it back, expect the same bytes.

    The strongest statement the store can make about itself. If this passes, the
    hand-serialiser reproduces a file neither this pipeline nor its schema wrote.
    """
    original = (FIXTURE / "course.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(original)
    data.pop("schema_version", None)
    assert dump_manifest(CourseManifest.model_validate(data)) == original


def test_manifest_round_trips_twice():
    """Idempotent, not merely correct once.

    A serialiser that is stable only on input it did not produce would still churn the
    tree on every run after the first.
    """
    original = (FIXTURE / "course.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(original)
    data.pop("schema_version", None)
    once = dump_manifest(CourseManifest.model_validate(data))
    again = yaml.safe_load(once)
    again.pop("schema_version", None)
    assert dump_manifest(CourseManifest.model_validate(again)) == once


def test_empty_modules_is_explicit():
    """`modules: []`, never a bare `modules:`.

    A bare key reads back as null rather than as no modules, the schema rejects it,
    and a course could not be scaffolded before it had been planned.
    """
    from stay.store.manifest import blank_manifest

    text = dump_manifest(blank_manifest("x", "X", today="2026-08-13"))
    assert "modules: []" in text
    assert yaml.safe_load(text)["modules"] == []


# --- the four PyYAML defaults that would reformat every course --------------------


def test_keys_keep_schema_order():
    """PyYAML sorts keys by default, which is the reading order thrown away."""
    text = dump_yaml({"zebra": 1, "alpha": 2, "middle": 3})
    assert text.splitlines() == ["zebra: 1", "alpha: 2", "middle: 3"]


def test_block_sequences_are_indented():
    """PyYAML writes sequence items flush with their parent key; every course indents them."""
    text = dump_yaml({"modules": [{"id": "m01"}]})
    assert "  - id: m01" in text


def test_multiline_strings_use_literal_block_style():
    """Otherwise a paragraph becomes a double-quoted scalar full of \\n -- unreviewable."""
    text = dump_yaml({"brief": "One line.\n\nAnother line.\n"})
    assert text.startswith("brief: |")
    assert "\\n" not in text


def test_unicode_is_not_escaped():
    """An em dash must survive as an em dash, not as \\u2014."""
    text = dump_yaml({"note": "a — b"})
    assert "—" in text


# --- quoting is delegated, because hand-rolled checks miss these ------------------


@pytest.mark.parametrize(
    "title",
    [
        "- leading dash",
        "trailing colon:",
        "yes",
        "no",
        "null",
        "12345",
        "a: b",
        "#hash",
        "quote's",
        'double "quote"',
        "@at",
        "*star",
        "café — naïve",
    ],
)
def test_awkward_titles_survive_the_manifest(title):
    """A title is free text, and YAML has opinions about a lot of free text."""
    from stay.store.manifest import blank_manifest

    manifest = blank_manifest("x", "placeholder", today="2026-08-13")
    manifest.course.title = title
    text = dump_manifest(manifest)
    assert yaml.safe_load(text)["course"]["title"] == title


def test_awkward_artefact_values_survive_dump_yaml():
    payload = {"a": "no", "b": "1.0", "c": "- x", "d": "x: y", "e": "", "f": "~"}
    # An empty string is not a valid artefact field, but the serialiser should not be
    # the thing that decides that.
    assert yaml.safe_load(dump_yaml(payload)) == payload


# --- slugs -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("What is a container?", "what-is-a-container"),
        ("HTTP/2 & you", "http-2-you"),
        ("  spaced  out  ", "spaced-out"),
        ("Café Naïve", "cafe-naive"),
        ("--already--slugged--", "already-slugged"),
    ],
)
def test_slugify(title, expected):
    assert slugify(title) == expected


def test_slugify_never_ends_in_a_dash_after_truncation():
    """The 60-character cut can land on a separator, and a trailing dash in a directory
    name is the kind of thing nobody notices until a path comparison fails."""
    assert not slugify("a" * 59 + " word").endswith("-")
