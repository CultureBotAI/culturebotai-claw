"""Read a source map: the JSON file that says where privately held article text is.

The quote gate can compare a quote only with an abstract the Mech caches.
Privately held article text stays out of every repository; claw
reaches it solely through this map, kept outside the repositories by whoever
holds the text. Claw is told nothing about where that text lives except each
file's absolute path. Version 1:

    {"schema_version": 1,
     "entries": [{"reference": "PMID:123", "path": "/absolute/path/to/file",
                  "sha256": "<64 lowercase hex digits>", "kind": "fulltext",
                  "media_type": "application/xml", "rights": "<label>"}]}

`reference` is parsed the way the gate parses a citation and kept in the
gate's spelling (`PMID:<n>` for a PMID, a lower-case `DOI:<doi>` for a DOI), so `doi:10.1/AB`
and `DOI:10.1/ab` are one key. `kind` is `fulltext` or `pdf`; `rights` is a
free label that claw keeps but never acts on. If several entries share a
reference, exactly one must carry `"selected": true`. Keys outside this format
are counted per occurrence. Their names and values stay out of reports.
Every object must have unique member names, even within ignored metadata.

Loading fails as a whole, and then no quote is compared, when an entry's path
is relative or not in normal form, sits within a checkout under examination or
within any other git checkout (`refuse_inside`), names no file, or names a file
whose bytes do not hash to the entry's sha256; when several entries share a
reference and not exactly one is selected; or when any field is malformed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, BinaryIO

from kg_microbe_evidence import (
    _PMID,
    EvidenceError,
    FileId,
    file_id,
    normalize_doi,
    read_input_text,
)

SCHEMA_VERSION = 1
KINDS = ("fulltext", "pdf")
REQUIRED = ("reference", "path", "sha256", "kind", "media_type", "rights")
OPTIONAL = ("selected",)
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
# type/subtype, without parameters (RFC 6838 restricted names).
_MEDIA_TYPE = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*\Z", re.IGNORECASE)
# Links followed one by one when looking for where a path's name and file live.
MAX_LINKS = 40


class _Problem(Enum):
    LINKS = f"passes through more than {MAX_LINKS} links"
    MECH = "is within the Mech checkout"
    CLAW = "is within the claw checkout"
    CHECKOUT = "is within the checkout"
    GIT = "is within a git checkout"
    INSPECTION = "cannot be inspected"
    OBJECT = "must be an object"
    REQUIRED = "{field} must be nonempty text"
    SELECTION = "selected must be true or false"
    REFERENCE = "reference must be PMID:<number> or a DOI"
    KIND = f"kind must be one of {', '.join(KINDS)}"
    MEDIA = "media_type must be a type/subtype media type"
    DIGEST = "sha256 must be 64 lowercase hexadecimal digits"
    RELATIVE = "path must be absolute"
    NORMAL = "path must be normalized"
    ABSENT = "no file at the mapped path"
    UNREADABLE = "the mapped file cannot be read"
    MISMATCH = "the mapped file does not hash to the entry's sha256"
    DUPLICATE = "source map contains a duplicate JSON member"
    JSON = "source map cannot be read as JSON"
    DOCUMENT = "source map must be a JSON object"
    VERSION = f"source map schema_version must be {SCHEMA_VERSION}"
    EMPTY = "source map must list at least one entry"
    CHOICE = "source map: {total} entries, {selected} of them selected; select exactly one"


class SourceMapError(EvidenceError):
    """Only a known problem and its constrained fields may reach the command."""

    def __init__(self, problem: _Problem, *, entry: int = 0, field: str = "",
                 what: str = "", total: int = 0, selected: int = 0) -> None:
        if (not isinstance(problem, _Problem) or any(type(n) is not int for n in (entry, total, selected))
                or (field and field not in REQUIRED)):
            super().__init__("source map is invalid")
            return
        message = problem.value.format(field=field, total=total, selected=selected)
        if what:
            label = what if what in ("output directory", "source map") else "path"
            message = f"{label} {message}"
        if entry:
            separator = " " if problem is _Problem.OBJECT else ": "
            message = f"source map entry {entry}{separator}{message}"
        super().__init__(message)


@dataclass(frozen=True)
class SourceEntry:
    """The one file used for one reference."""

    reference: str
    path: Path
    sha256: str
    kind: str
    media_type: str
    rights: str
    identity: FileId = field(repr=False)


@dataclass(frozen=True)
class SourceMap:
    entries: Mapping[str, SourceEntry]
    entry_count: int
    unread_key_count: int
    # A report must also leave unselected and uncited files alone.
    input_paths: tuple[Path, ...] = field(repr=False)
    input_ids: frozenset[FileId] = field(repr=False)


def normalize_reference(value: str) -> str | None:
    """A citation in the gate's spelling (`PMID:<n>` for a PMID, `DOI:<doi>` for a DOI), or None.

    A PMID must carry its prefix: outside a native `pmid` slot the gate never
    reads a bare number as one. A DOI may be written in any form the gate
    accepts, and is lowercased as the gate lowercases it.
    """
    text = value.strip()
    if text.upper().startswith("PMID:"):
        match = _PMID.fullmatch(text)
        return f"PMID:{match.group(1)}" if match else None
    doi = normalize_doi(text)
    return f"DOI:{doi}" if doi else None


def _identity(path: Path) -> FileId | None:
    """The device and inode of what `path` names after links, or None if nothing is there."""
    try:
        status = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return file_id(status)


def _places(path: Path, what: str, entry: int) -> Iterator[Path]:
    """Every directory `path` could be said to lie in, the path itself included.

    That is each ancestor of the path as written, of every link it passes
    through on the way to its file (a link's target counts as written in the
    link's directory), and of the fully resolved path.
    """
    # Expand each link before descending further. Resolving a whole parent
    # at once can hide an intermediate link inside a checkout.
    pending = list(reversed(path.absolute().parts))
    hop = Path()
    links = 0
    while pending:
        hop /= pending.pop()
        yield hop
        if hop.is_symlink():
            links += 1
            if links > MAX_LINKS:
                raise SourceMapError(_Problem.LINKS, what=what, entry=entry)
            pending.extend(reversed(Path(os.readlink(hop)).parts))
            hop = hop.parent
    resolved = path.resolve()
    yield resolved
    yield from resolved.parents


def refuse_inside(path: Path, roots: Mapping[str, Path], what: str, *, entry: int = 0) -> None:
    """Raise if `path` lies inside any named root or inside any git checkout.

    Containment is decided by identity, not by spelling: the device and inode
    of every existing directory on the way to `path` (as written, through
    each link, and resolved) are compared with each root's, so a different
    letter case on a case-insensitive volume, another name for the same
    volume, or a link from elsewhere cannot hide a root. A root that does not
    exist contains nothing. Any of those directories holding git metadata (a
    `.git` directory, or the `.git` file of a worktree or submodule) is a
    checkout too, whatever repository it belongs to, and is refused as well.
    """
    try:
        places = list(dict.fromkeys(_places(path, what, entry)))
        identities = {_identity(place) for place in places} - {None}
        for name, root in roots.items():
            if _identity(root) in identities:
                problem = {"Mech checkout": _Problem.MECH, "claw checkout": _Problem.CLAW}.get(
                    name, _Problem.CHECKOUT
                )
                raise SourceMapError(problem, what=what, entry=entry)
        if any(os.path.lexists(place / ".git") for place in places):
            raise SourceMapError(_Problem.GIT, what=what, entry=entry)
    except SourceMapError:
        raise
    except (OSError, ValueError, RuntimeError):
        # Direct callers need the same privacy boundary as the map reader.
        if entry:
            raise SourceMapError(_Problem.UNREADABLE, entry=entry) from None
        raise SourceMapError(_Problem.INSPECTION, what=what) from None


def file_sha256(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1 << 20), b""):
        digest.update(block)
    return digest.hexdigest()


def _entry(raw: object, number: int, roots: Mapping[str, Path]) -> tuple[SourceEntry, bool]:
    if not isinstance(raw, dict):
        raise SourceMapError(_Problem.OBJECT, entry=number)
    for name in REQUIRED:
        value = raw.get(name)
        if not isinstance(value, str) or not value.strip():
            raise SourceMapError(_Problem.REQUIRED, entry=number, field=name)
    selected = raw.get("selected", False)
    if not isinstance(selected, bool):
        raise SourceMapError(_Problem.SELECTION, entry=number)
    reference = normalize_reference(raw["reference"])
    if reference is None:
        raise SourceMapError(_Problem.REFERENCE, entry=number)
    if raw["kind"] not in KINDS:
        raise SourceMapError(_Problem.KIND, entry=number)
    if not _MEDIA_TYPE.fullmatch(raw["media_type"]):
        raise SourceMapError(_Problem.MEDIA, entry=number)
    if not _SHA256.fullmatch(raw["sha256"]):
        raise SourceMapError(_Problem.DIGEST, entry=number)
    path = Path(raw["path"])
    if not path.is_absolute():
        raise SourceMapError(_Problem.RELATIVE, entry=number)
    if str(path) != raw["path"] or ".." in path.parts:
        raise SourceMapError(_Problem.NORMAL, entry=number)
    try:
        refuse_inside(path, roots, "path", entry=number)
        if not path.is_file():
            raise SourceMapError(_Problem.ABSENT, entry=number)
        with path.open("rb") as stream:
            identity = file_id(os.fstat(stream.fileno()))
            actual = file_sha256(stream)
    except SourceMapError:
        raise
    except (OSError, ValueError, RuntimeError):
        raise SourceMapError(_Problem.UNREADABLE, entry=number) from None
    if actual != raw["sha256"]:
        raise SourceMapError(_Problem.MISMATCH, entry=number)
    entry = SourceEntry(reference, path, raw["sha256"], raw["kind"], raw["media_type"].lower(),
                        raw["rights"], identity)
    return entry, selected


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate decoded names before a dict can silently discard one."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SourceMapError(_Problem.DUPLICATE)
        result[key] = value
    return result


def load_source_map(path: Path, roots: Mapping[str, Path]) -> SourceMap:
    """Read and check a whole map; any problem raises `SourceMapError`.

    `roots` names the checkouts no mapped file may lie in, for example
    `{"Mech checkout": ..., "claw checkout": ...}`.
    """
    opened: set[FileId] = set()
    try:
        document: Any = json.loads(read_input_text(path, opened), object_pairs_hook=_unique_object)
    except SourceMapError:
        raise
    except (OSError, ValueError, RecursionError):
        raise SourceMapError(_Problem.JSON) from None
    if not isinstance(document, dict):
        raise SourceMapError(_Problem.DOCUMENT)
    version = document.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise SourceMapError(_Problem.VERSION)
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list) or not raw_entries:
        raise SourceMapError(_Problem.EMPTY)
    unread = sum(key not in ("schema_version", "entries") for key in document)
    candidates: dict[str, list[tuple[SourceEntry, bool]]] = {}
    for number, raw in enumerate(raw_entries, start=1):
        entry, selected = _entry(raw, number, roots)
        opened.add(entry.identity)
        unread += sum(key not in (*REQUIRED, *OPTIONAL) for key in raw)
        candidates.setdefault(entry.reference, []).append((entry, selected))
    chosen: dict[str, SourceEntry] = {}
    for reference, found in sorted(candidates.items()):
        if len(found) == 1:
            chosen[reference] = found[0][0]
            continue
        picked = [entry for entry, selected in found if selected]
        if len(picked) != 1:
            raise SourceMapError(_Problem.CHOICE, total=len(found), selected=len(picked))
        chosen[reference] = picked[0]
    inputs = tuple(entry.path for group in candidates.values() for entry, _ in group)
    return SourceMap(chosen, len(raw_entries), unread, (path, *inputs), frozenset(opened))
