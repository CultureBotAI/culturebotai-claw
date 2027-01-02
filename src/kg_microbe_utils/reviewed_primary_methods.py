"""Bind reviewed MIM primary-row corrections to their captured subject and scope."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import ModuleType

INDEX = "mappings/reviewed_primary_mapping_methods.json"
CONTRACT = "src/mediaingredientmech/primary_mapping_methods.py"
MARKER = "# # claw-reviewed-primary-method-rows-v1 "
ALLOWED = {"mapping_justification", "confidence"}
METHOD_SCOPE = "mapping_method"
COMMENT_SCOPE = "chemical_scope_comment"
COMMENT_WITHOUT_CONFIDENCE = "chemical_scope_comment_without_confidence"
NATIVE_COLUMNS = (
    "subject_id", "subject_label", "predicate_id", "object_id", "object_label",
    "object_source", "mapping_justification", "source", "mapping_date", "confidence",
    "comment", "other", "validation_method",
)


def control_paths(root):
    return {root / INDEX, root / CONTRACT}


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate reviewed primary JSON key: {key}")
        obj[key] = value
    return obj


def _row_digest(row):
    return _digest(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def verify_combined_proposal(raw, expected_sha, generated_sha, row):
    """Authenticate the signed two-field scope, generated preimage and complete proposal."""
    if (not isinstance(row, dict) or set(row) != set(NATIVE_COLUMNS)
            or not all(isinstance(value, str) for value in row.values())):
        raise ValueError("Signed comment and confidence proposal requires a complete native row")
    subject = row["subject_id"]
    if not isinstance(raw, bytes) or _digest(raw) != expected_sha:
        raise ValueError(f"Changed signed comment and confidence proposal for {subject}")
    proposal = json.loads(raw, object_pairs_hook=_unique)
    if (not isinstance(proposal, dict) or proposal.get("subject_id") != subject
            or proposal.get("correction_scope", COMMENT_WITHOUT_CONFIDENCE) != COMMENT_WITHOUT_CONFIDENCE
            or proposal.get("prospective_edit_fields_from_generation") != ["comment", "confidence"]
            or proposal.get("historical_replacement_sha256") != generated_sha
            or proposal.get("proposed_row") != row or proposal.get("proposed_row_sha256") != _row_digest(row)):
        raise ValueError(f"Signed field list or complete comment and confidence row differs for {subject}")


def _index_scopes(index, entries, captured=None):
    """Read the named scopes independently from the same Git-verified index as MIM."""
    if index is None:
        return {}
    document = json.loads(index, object_pairs_hook=_unique)
    if not isinstance(document, dict):
        raise ValueError("Invalid reviewed primary index")
    version = document.get("schema_version", 1)
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("Unknown reviewed primary index version")
    if version == 1:
        if any(getattr(entry, "correction_scope", METHOD_SCOPE) != METHOD_SCOPE
               for entry in entries.values()):
            raise ValueError("Legacy reviewed primary index permits only mapping methods")
        return {}

    scopes = {}
    allowed_scopes = {METHOD_SCOPE, COMMENT_SCOPE}
    if version == 3:
        allowed_scopes.add(COMMENT_WITHOUT_CONFIDENCE)
    if not isinstance(document.get("entries"), list):
        raise ValueError("Missing reviewed primary scope roster")
    for item in document["entries"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid reviewed primary scope entry")
        subject = item.get("subject_id")
        scope = item.get("correction_scope")
        owner = item.get("owner")
        if (not isinstance(subject, str) or subject not in entries or subject in scopes
                or not isinstance(scope, str) or scope not in allowed_scopes or not isinstance(owner, dict)):
            raise ValueError("Invalid reviewed primary scope roster")
        entry = entries[subject]
        if (getattr(entry, "correction_scope", None) != scope
                or entry.owner_path != owner.get("path")
                or entry.generated_sha256 != item.get("generated_row_sha256")):
            raise ValueError(f"Captured reviewed primary scope, owner or preimage differs for {subject}")
        if scope == COMMENT_WITHOUT_CONFIDENCE:
            ref = item.get("proposal")
            if not isinstance(ref, dict) or not isinstance(ref.get("path"), str):
                raise ValueError(f"Missing signed comment and confidence proposal for {subject}")
            verify_combined_proposal((captured or {}).get(ref["path"]), ref.get("sha256"),
                                     entry.generated_sha256, entry.reviewed_row)
        scopes[subject] = scope
    if set(scopes) != set(entries):
        raise ValueError("Native reviewed primary roster differs from the captured index")
    return scopes


def verify_field_change(scope, original, reviewed):
    """Check the exact permitted field changes against an authenticated generated row."""
    if scope == COMMENT_WITHOUT_CONFIDENCE and set(original) != set(reviewed):
        raise ValueError("A scoped comment and confidence correction requires identical row fields")
    subject = original["subject_id"]
    changed = {key for key in original if reviewed[key] != original[key]}
    if scope == COMMENT_WITHOUT_CONFIDENCE:
        try:
            score = Decimal(original["confidence"])
        except InvalidOperation:
            score = Decimal("NaN")
        if (changed != {"comment", "confidence"} or original["comment"] != ""
                or not reviewed["comment"].strip() or any(c in reviewed["comment"] for c in "\t\r\n")
                or reviewed["confidence"] != "" or not score.is_finite() or not 0 <= score <= 1):
            raise ValueError(f"Reviewed primary requires a new comment and removal of a numeric confidence for {subject}")
    elif scope == COMMENT_SCOPE:
        if changed != {"comment"} or original["comment"] != "" or not reviewed["comment"].strip():
            raise ValueError(f"Reviewed primary scope requires only a newly supplied comment for {subject}")
    elif scope != METHOD_SCOPE or changed - ALLOWED:
        raise ValueError(f"Reviewed primary correction exceeds its approved two fields for {subject}")


def _verify_git_controls(root, controls):
    """Authenticate executable bytes and optional membership before compilation."""
    def git(*args):
        run = subprocess.run(["git", "--no-replace-objects", "-C", str(root), *args],
                             capture_output=True)
        if run.returncode:
            raise ValueError("Cannot verify reviewed primary inputs against the selected MIM commit")
        return run.stdout

    if Path(git("rev-parse", "--show-toplevel").decode().strip()) != root:
        raise ValueError("Reviewed primary source must be a physical MIM Git root")
    head = git("rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    tracked = {}
    for item in git("ls-tree", "-z", head, "--", INDEX, CONTRACT).split(b"\0"):
        if not item:
            continue
        identity, name = item.split(b"\t")
        mode, kind, oid = identity.split()
        if mode not in {b"100644", b"100755"} or kind != b"blob":
            raise ValueError("Reviewed primary Git controls must be ordinary tracked files")
        tracked[root / name.decode()] = git("cat-file", "blob", oid.decode())
    for path, raw in controls.items():
        if tracked.get(path) != raw:
            raise ValueError(f"Reviewed primary control differs from the selected MIM commit: {path}")


def discover(root, snapshot):
    """Compile only the fixed maintained module and discover its finite input set."""
    controls = {path: snapshot[path] for path in control_paths(root)}
    _verify_git_controls(root, controls)
    index = controls[root / INDEX]
    module = None
    paths = set()
    if index is not None:
        raw = controls[root / CONTRACT]
        if raw is None:
            raise ValueError("Reviewed primary methods index requires its native MIM contract")
        name = "_captured_mim_primary_methods_" + _digest(raw)
        module = ModuleType(name)
        module.__file__ = str(root / CONTRACT)
        # Dataclass annotations resolve against the declaring module while compiling.
        previous = sys.modules.get(name)
        sys.modules[name] = module
        try:
            exec(compile(raw, module.__file__, "exec", dont_inherit=True), module.__dict__)
        finally:
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
        declared = module.required_inputs(index)
        if not isinstance(declared, set):
            raise ValueError("Native reviewed primary input membership must be a set")
        for relative in declared:
            if (not isinstance(relative, str) or not relative or relative.startswith("/")
                    or "\\" in relative or any(ord(c) < 32 for c in relative)
                    or any(part in {"", ".", ".."} for part in relative.split("/"))
                    or relative in {INDEX, CONTRACT}):
                raise ValueError(f"Invalid reviewed primary input path: {relative!r}")
            paths.add(root / relative)
    return Selection(root, controls, paths, module)


@dataclass
class Selection:
    root: Path
    controls: dict
    paths: set
    module: ModuleType | None

    def load(self, snapshot, *, parse_review_bundle):
        if any(snapshot[p] != raw for p, raw in self.controls.items()):
            raise ValueError("Reviewed primary index or contract changed during capture")
        captured = {}
        for path in self.paths:
            raw = snapshot[path]
            if raw is None:
                raise ValueError(f"Missing reviewed primary input: {path}")
            captured[path.relative_to(self.root).as_posix()] = raw
        entries = {}
        if self.module is not None:
            entries = self.module.load_reviewed(
                self.controls[self.root / INDEX], captured, parse_review_bundle=parse_review_bundle)
        if not isinstance(entries, dict) or not all(
            isinstance(subject, str) and re.fullmatch(r"MIM:[0-9]{7}", subject)
            for subject in entries
        ):
            raise ValueError("Invalid native reviewed primary owner roster")
        scopes = _index_scopes(self.controls[self.root / INDEX], entries, captured)
        return Enrollment(self, entries, scopes, {})


@dataclass
class Enrollment:
    selection: Selection
    entries: dict
    scopes: dict
    applied: dict

    def apply_owner(self, subject, path, record_rows):
        if subject not in self.entries:
            return
        if not record_rows or subject in self.applied:
            raise ValueError(f"Reviewed primary row missing or duplicated for {subject}")
        entry = self.entries[subject]
        relative = path.relative_to(self.selection.root).as_posix()
        if entry.owner_path != relative:
            raise ValueError(f"Reviewed primary owner path differs for {subject}")
        original = record_rows[0]
        if original["subject_id"] != subject:
            raise ValueError(f"Generated primary subject differs for {subject}")
        if _row_digest(original) != entry.generated_sha256:
            raise ValueError(f"Reviewed primary preimage differs for {subject}")
        reviewed = self.selection.module.apply_reviewed(entry, dict(original), relative)
        if (not isinstance(reviewed, dict) or set(reviewed) != set(original)
                or reviewed != entry.reviewed_row
                or not all(isinstance(value, str) for value in reviewed.values())):
            raise ValueError(f"Reviewed primary output differs from its complete approved row for {subject}")
        verify_field_change(self.scopes.get(subject, METHOD_SCOPE), original, reviewed)
        self.applied[subject] = dict(reviewed)
        record_rows[0] = dict(reviewed)

    def proof(self):
        if set(self.applied) != set(self.entries):
            raise ValueError("Some enrolled primary owners were missing from generation")
        return {subject: {**({"correction_scope": self.scopes[subject]} if subject in self.scopes else {}),
                          "owner_path": self.entries[subject].owner_path,
                          "generated_sha256": self.entries[subject].generated_sha256,
                          "reviewed_row": row} for subject, row in sorted(self.applied.items())}

    def marker(self, columns):
        items = [[subject, row["object_id"], _digest(_row_bytes(row, columns))]
                 for subject, row in sorted(self.applied.items())]
        return MARKER + json.dumps(items, separators=(",", ":")) + "\n" if items else ""

    def verify_tsv(self, raw, columns):
        self.proof()
        marker = self.marker(columns)
        if marker:
            verify_marked_rows(raw, marker.encode())


def _row_bytes(row, columns):
    if set(columns) != set(row) or any(
        any(char in row[key] for char in "\t\r\n") for key in columns
    ):
        raise ValueError("Reviewed primary must be one complete native SSSOM row")
    return "\t".join(row[key] for key in columns).encode()


def verify_marked_rows(raw, marker):
    """Verify physical TSV rows, including after a proposed ordinary audit stamp."""
    lines = raw.split(b"\n")
    markers = [line for line in lines if line.startswith(MARKER.encode())]
    if markers != [marker.rstrip(b"\n")]:
        raise ValueError("Reviewed primary row marker changed")
    items = json.loads(markers[0][len(MARKER):])
    wanted = {(subject.encode(), obj.encode()): digest for subject, obj, digest in items}
    if not wanted or len(wanted) != len(items):
        raise ValueError("Invalid reviewed primary row marker")
    seen = set()
    body = (line for line in lines if line and not line.startswith(b"#"))
    if next(body, None) != "\t".join(NATIVE_COLUMNS).encode():
        raise ValueError("Reviewed primary column header differs")
    for line in body:
        cells = line.split(b"\t")
        if len(cells) != len(NATIVE_COLUMNS):
            raise ValueError("Invalid marked SSSOM row")
        key = cells[0], cells[3]
        if key in wanted:
            if key in seen or _digest(line) != wanted[key]:
                raise ValueError("Reviewed primary row conflicts with generated or audited payload")
            seen.add(key)
    if seen != set(wanted):
        raise ValueError("Reviewed primary row missing from output")

