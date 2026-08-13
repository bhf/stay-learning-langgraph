"""Reading and writing artefacts, and the YAML settings that keep diffs honest.

Why the serialiser settings are spelled out here: the Astro viewer reads these files,
and courses written by v1 and v2 are already on disk. A serialiser that reformats a
file it did not change turns a one-quiz regeneration into a whole-course diff -- and
"17 of 19 files byte-identical after regenerating one quiz" is a property v1 measured
and put in its README. PyYAML gets four things wrong by default, and each of them
alone is enough to reformat every course the first time this pipeline touches one.

**PyYAML, not ruamel.** Reads have to match `yaml.safe_load` exactly, because
`rules.py:unquoted_colon` reasons about what `safe_load` does to
`- a thing: with a colon` -- a different parser's node model would need that check
rewritten, and it is part of the parity contract.
"""

from __future__ import annotations

import hashlib
from typing import Any, TypeVar

import yaml
from pydantic import ValidationError

from stay.constants import SCHEMA_VERSION
from stay.schemas.common import Artefact
from stay.store.paths import resolve

ArtefactT = TypeVar("ArtefactT", bound=Artefact)


class ArtefactError(Exception):
    """A file that exists but is not the shape its schema says.

    Carried rather than raised past `load_course`, so one malformed artefact is a
    reported problem and the other eighteen still load. A pipeline that dies on the
    first bad file cannot tell you what else is wrong.
    """

    def __init__(self, path: str, detail: str) -> None:
        super().__init__(f"{path}: {detail}")
        self.path = path
        self.detail = detail


class ArtefactDumper(yaml.SafeDumper):
    def increase_indent(self, flow: bool = False, indentless: bool = False):
        # PyYAML writes block sequences flush with their parent key:
        #     modules:
        #     - id: m01
        # The `yaml` npm package v2 used indents them, and so does every course
        # already in the repository. Forcing indentless=False restores that.
        return super().increase_indent(flow, False)


def _represent_str(dumper: yaml.Dumper, data: str):
    # A multi-paragraph string has no plain representation, so PyYAML falls back to a
    # double-quoted scalar with \n escapes -- unreadable, and unreviewable in a diff.
    # Literal block style keeps the paragraphs as paragraphs.
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


ArtefactDumper.add_representer(str, _represent_str)


def dump_yaml(payload: Any) -> str:
    return yaml.dump(
        payload,
        Dumper=ArtefactDumper,
        # PyYAML sorts keys, which would reorder every artefact away from the order
        # its schema declares -- and the schema order is the reading order.
        sort_keys=False,
        default_flow_style=False,
        # Without this every em dash in the prose becomes —.
        allow_unicode=True,
        width=100,
        indent=2,
    )


def dump_artefact(model: Artefact) -> str:
    """Serialise with `schema_version` first.

    The version is a property of the file, not of the artefact, which is why no model
    carries it: an agent asked to fill in a constant will eventually get it wrong.
    """
    return dump_yaml({"schema_version": SCHEMA_VERSION, **model.dump()})


def read_yaml(slug: str, relative: str) -> dict[str, Any]:
    path = resolve(slug, relative)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ArtefactError(relative, f"will not parse: {exc}") from exc
    if not isinstance(data, dict):
        found = "nothing" if data is None else type(data).__name__
        raise ArtefactError(relative, f"expected a mapping at the top level, found {found}")
    return data


def read_artefact[T: Artefact](slug: str, relative: str, model: type[T]) -> T:
    data = read_yaml(slug, relative)
    version = data.pop("schema_version", None)
    if version is not None and version != SCHEMA_VERSION:
        raise ArtefactError(relative, f"schema_version {version}, expected {SCHEMA_VERSION}")
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "(root)"
        raise ArtefactError(relative, f"{where}: {first['msg']}") from exc


def read_artefact_if_present[T: Artefact](
    slug: str, relative: str, model: type[T]
) -> T | None:
    return read_artefact(slug, relative, model) if exists(slug, relative) else None


def read_text(slug: str, relative: str) -> str:
    return resolve(slug, relative).read_text(encoding="utf-8")


def read_text_if_present(slug: str, relative: str) -> str | None:
    return read_text(slug, relative) if exists(slug, relative) else None


def write_text(slug: str, relative: str, content: str) -> str:
    path = resolve(slug, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return relative


def write_artefact(slug: str, relative: str, model: Artefact) -> str:
    return write_text(slug, relative, dump_artefact(model))


def exists(slug: str, relative: str) -> bool:
    return resolve(slug, relative).is_file()


def hash_content(content: str | bytes) -> str:
    """sha256, truncated to 16 hex characters.

    Short enough that a `.state/hashes.json` diff is readable, long enough that a
    collision is not a thing that happens. Ported from v2's `hashContent`, and the
    length is part of the on-disk format rather than a preference.
    """
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()[:16]


def hash_file(slug: str, relative: str) -> str | None:
    """The hash of what is actually on disk, or None if it is not.

    Re-read rather than hashed in memory on the way past. v2's argument, kept: it
    keeps a copy of every lesson out of the run store, and it is the more honest
    hash -- of the bytes that are there, not of the bytes we believe we wrote.
    """
    path = resolve(slug, relative)
    return hash_content(path.read_bytes()) if path.is_file() else None
