"""Compare a relocated historical MIM diagnostic to the original physical November outputs (#1389, 2026-12-09)."""

import argparse
import csv
import difflib
import io
import json
from pathlib import Path, PurePosixPath

from check_mim_sssom_staging_1389 import digest, read_manifest, require

ORIGINAL = "98039a72d330009ce2de60b2562720d0f4d70b06c28dcf99426e15f4c5f05963"
CAS_REQUEST = "a8bdf898e2ec9edabf49e93f0bf696f94bec49bfaed35d39ade7d8cdd8494e27"
REGISTRY_REQUEST = "80ab90b0ff326768ffe62d16989d92a1b9eab633981119f97b2e4095402697dc"
ANCHORS = {
    "mim": "data/ids/mim_id_registry.tsv",
    "kg_microbe": "mappings/kgmicrobe_unified_entity_mappings.sssom.tsv.gz",
    "claw": "scripts/build_mim_ingredient_sssom.py",
}
FILES = {"sssom": "candidate.sssom.tsv", "suppressed_aliases": "suppressed_aliases.tsv"}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def indexed(rows, key):
    result = {key(row): row for row in rows}
    require(len(result) == len(rows), "Duplicate key in native data")
    return result


def tsv(raw, comments=False):
    lines = raw.decode().splitlines(keepends=True)
    offset = 0
    while comments and offset < len(lines) and lines[offset].startswith("#"):
        offset += 1
    reader = csv.DictReader(
        io.StringIO("".join(lines[offset:]), newline=""),
        delimiter="\t",
        quoting=csv.QUOTE_NONE if comments else csv.QUOTE_MINIMAL,
    )
    header = reader.fieldnames
    require(header and len(set(header)) == len(header), "Missing or ambiguous native TSV columns")
    rows = list(reader)
    require(
        all(None not in row and None not in row.values() for row in rows),
        "Malformed native TSV row",
    )
    return "".join(lines[:offset]), header, rows


class Inventory:
    def __init__(self, doc):
        entries = indexed(doc["source_inputs"], lambda row: row["path"])
        self.paths = {name: row["sha256"] for name, row in entries.items()}
        self.roots = {}
        for repository, anchor in ANCHORS.items():
            matches = [name for name in entries if name.endswith("/" + anchor)]
            require(
                len(matches) == 1 and self.paths[matches[0]],
                "Ambiguous or uncaptured repository anchor",
            )
            self.roots[repository] = matches[0][: -len(anchor) - 1]
        require(len(set(self.roots.values())) == 3, "Repository roots overlap exactly")
        self.by_repo = {repo: {} for repo in self.roots}
        for name, pin in self.paths.items():
            repo, relative = self.locate(name)
            self.by_repo[repo][relative] = pin

    def locate(self, name):
        path = PurePosixPath(name)
        require(
            path.is_absolute() and str(path) == name and ".." not in path.parts,
            "Noncanonical input locator",
        )
        matches = [
            (len(root), repo, str(path.relative_to(root)))
            for repo, root in self.roots.items()
            if path.is_relative_to(root)
        ]
        require(matches, "Input falls outside its recorded repository roots")
        _, repo, relative = max(matches)
        return repo, relative

    def source_ref(self, name):
        path, separator, fragment = name.partition("#")
        if path not in self.paths or self.paths[path] is None:
            return ("literal", name)
        repo, relative = self.locate(path)
        return ("captured", repo, relative, self.paths[path], separator + fragment)


def physical(path, pin, archived=False):
    doc = read_manifest(path, pin)
    declared = indexed(doc["artifacts"], lambda row: row["role"])
    require(declared.keys() == FILES.keys(), "Wrong native product roster")
    files = {}
    parents = set()
    for role, name in FILES.items():
        source = Path(declared[role]["path"])
        local = path.parent / name
        parents.add(source.parent)
        require(
            source.is_absolute()
            and source.name == name
            and (archived or source == local.resolve()),
            "Native product reference differs from its physical file",
        )
        raw = local.read_bytes()
        require(digest(raw) == declared[role]["sha256"], f"Physical native product differs: {role}")
        files[role] = raw
    require(len(parents) == 1, "Native artifacts belong to different output roots")
    return doc, Inventory(doc), files


def dictionary_delta(before, after):
    return {
        key: {
            "before": before.get(key),
            "after": after.get(key),
            "change": "added"
            if key not in before
            else "removed"
            if key not in after
            else "changed",
        }
        for key in sorted(before.keys() | after.keys())
        if key not in before or key not in after or encoded(before[key]) != encoded(after[key])
    }


def row_delta(old, new, key, identities=None):
    left, right = indexed(old, key), indexed(new, key)
    changes, relocated = [], []
    for identifier in sorted(left.keys() | right.keys()):
        original, current = left.get(identifier), right.get(identifier)
        if original == current:
            continue
        if original is None or current is None:
            changes.append({"key": identifier, "before": original, "after": current})
            continue
        fields = dictionary_delta(original, current)
        if identities and fields.keys() == {"source_refs"}:
            a, b = (json.loads(row["source_refs"]) for row in (original, current))
            require(
                all(
                    isinstance(refs, list) and all(isinstance(ref, str) for ref in refs)
                    for refs in (a, b)
                ),
                "Malformed suppression source references",
            )
            canonical_json = (
                encoded(a).decode() == original["source_refs"]
                and encoded(b).decode() == current["source_refs"]
            )
            if (
                a != b
                and canonical_json
                and [identities[0].source_ref(ref) for ref in a]
                == [identities[1].source_ref(ref) for ref in b]
            ):
                relocated.append({"key": identifier, "references": len(a)})
                continue
        changes.append({"key": identifier, "fields": fields})
    return {
        "before_rows": len(old),
        "after_rows": len(new),
        "same_key_order": list(left) == list(right),
        "row_differences": changes,
        "verified_path_only_rows": relocated,
    }


def physical_relocation(columns, original_rows, replay_rows, delta, original, replay):
    def serialize(rows):
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        return stream.getvalue().encode()

    def key(row):
        return row["subject_id"], row["token_key"]

    changed = {item["key"] for item in delta["verified_path_only_rows"]}
    latest = indexed(replay_rows, key)
    expected = [
        {**row, "source_refs": latest[key(row)]["source_refs"]} if key(row) in changed else row
        for row in original_rows
    ]
    return serialize(original_rows) == original and serialize(expected) == replay


def cas_accounting(doc, rows):
    authority = doc["cas_dispositions"]
    require(
        authority["sha256"] == CAS_REQUEST and authority["scientific_approval_added"] is False,
        "Different historical CAS request or scientific scope",
    )
    selected = indexed(authority["content"]["entries"], lambda row: row["entry_id"])
    held = indexed(authority["held_rows"], lambda row: row["entry_id"])
    retired = set(authority["retired_entries"])
    require(
        len(retired) == len(authority["retired_entries"]) == 2
        and len(held) == 5
        and held.keys().isdisjoint(retired)
        and held.keys() | retired == selected.keys(),
        "Historical seven-CAS accounting differs",
    )
    result = []
    for identifier, entry in selected.items():
        owner = entry["owner"]["mim_id"]
        tokens = entry["invalid_tokens"]
        action = entry["action"]
        observation = {
            "entry_id": identifier,
            "subject": owner,
            "action": action,
            "original_position": entry["row_position"],
            "canonical_row_sha256": digest(encoded(entry["row"])),
        }
        if identifier in held:
            item = held[identifier]
            pos = item["candidate_position"]
            require(
                action == "RETAIN_INVALID_CAS_WITHHOLD"
                and item["mandatory_disposition"] == "WITHHOLD"
                and item["historical_row"] == entry["row"]
                and item["invalid_tokens"] == tokens
                and type(pos) is int
                and 0 < pos <= len(rows)
                and rows[pos - 1] == item["candidate_row"]
                and rows[pos - 1]["subject_id"] == owner
                and rows[pos - 1]["predicate_id"] == entry["row"]["predicate_id"]
                and rows[pos - 1]["validation_method"] == ""
                and item["hold"] == entry["hold"]
                and all(t["token"] in rows[pos - 1][t["field"]].split("|") for t in tokens),
                "Held CAS row differs from its own physical native position",
            )
            observation.update(
                candidate_position=pos, candidate_row_sha256=digest(encoded(rows[pos - 1]))
            )
        else:
            require(
                action == "RETIRE_INVALID_CAS"
                and entry["hold"] is None
                and not any(
                    t["token"] in row.get(t["field"], "").split("|")
                    for row in rows
                    if row["subject_id"] == owner
                    for t in tokens
                ),
                "Retired CAS token persists on its historical owner",
            )
        result.append(observation)
    return sorted(result, key=lambda item: item["original_position"])


def manifest_fields(doc, inventory):
    """Keep native fields exact, translating only captured input locations and declared artifact roots."""

    def member(name):
        require(name in inventory.paths, "Manifest reference names an uncaptured file")
        return "/".join(inventory.locate(name))

    result = {k: v for k, v in doc.items() if k not in {"source_inputs", "artifacts"}}
    for field in ("cas_dispositions", "registry_retirement_proposal"):
        proof = result[field]
        require(
            inventory.paths.get(proof["path"]) == proof["sha256"],
            "Native authority path is unbound",
        )
        result[field] = {**proof, "path": member(proof["path"])}
    result["owner_candidate_accounting"] = [
        {**item, "path": member(item["path"])} for item in result["owner_candidate_accounting"]
    ]
    for field in ("owner_subjects", "producer_import_snapshot"):
        result[field] = {member(name): value for name, value in result[field].items()}
    for field in ("mapped_record_paths", "prior_stamp_sources"):
        result[field] = [member(name) for name in result[field]]
    return result


def cas_comparison(original, replay, old_outcomes, new_outcomes):
    """A matching physical outcome also requires the complete original reviewed request and evidence."""
    first, second = (
        indexed(proof["content"]["entries"], lambda item: item["entry_id"])
        for proof in (original, replay)
    )
    entry_changes = {}
    for identifier in sorted(first.keys() | second.keys()):
        changes = dictionary_delta(first.get(identifier, {}), second.get(identifier, {}))
        if changes:
            if "evidence" in changes:
                difference = changes["evidence"]
                changes["evidence"] = {
                    key + "_sha256": digest(encoded(difference[key])) for key in ("before", "after")
                }
            entry_changes[identifier] = changes
    fields = sorted(
        key
        for key in original.keys() | replay.keys()
        if key not in original
        or key not in replay
        or encoded(original[key]) != encoded(replay[key])
    )
    return {
        "original": old_outcomes,
        "replay": new_outcomes,
        "identical": not fields and encoded(old_outcomes) == encoded(new_outcomes),
        "native_proof_differences": fields,
        "historical_request_sha256": CAS_REQUEST,
        "historical_request_matches": "request" not in fields,
        "complete_reviewed_claims_match": "content" not in fields,
        "entry_differences": entry_changes,
    }


def compare(old, new):
    od, oi, of = old
    nd, ni, nf = new
    raw_old, cols_old, rows_old = tsv(of["sssom"], comments=True)
    raw_new, cols_new, rows_new = tsv(nf["sssom"], comments=True)
    require(
        len(rows_old) == od["emitted_rows"] and len(rows_new) == nd["emitted_rows"],
        "Physical mapping totals differ from native generation",
    )
    for doc in (od, nd):
        require(
            doc["registry_retirement_proposal"]["sha256"] == REGISTRY_REQUEST,
            "Different original registry-retirement proposal",
        )
    _, so, suppress_old = tsv(of["suppressed_aliases"])
    _, sn, suppress_new = tsv(nf["suppressed_aliases"])
    mappings = row_delta(rows_old, rows_new, lambda row: (row["subject_id"], row["object_id"]))
    suppression = row_delta(
        suppress_old, suppress_new, lambda row: (row["subject_id"], row["token_key"]), (oi, ni)
    )
    suppression["byte_identical_after_verified_source_relocations"] = physical_relocation(
        so,
        suppress_old,
        suppress_new,
        suppression,
        of["suppressed_aliases"],
        nf["suppressed_aliases"],
    )
    mappings["body_bytes_identical"] = (
        of["sssom"][len(raw_old.encode()) :] == nf["sssom"][len(raw_new.encode()) :]
    )
    historic_cas, current_cas = cas_accounting(od, rows_old), cas_accounting(nd, rows_new)
    old_fields, new_fields = manifest_fields(od, oi), manifest_fields(nd, ni)
    changed_fields = {}
    for field in sorted(old_fields.keys() | new_fields.keys()):
        if (
            field in old_fields
            and field in new_fields
            and encoded(old_fields[field]) == encoded(new_fields[field])
        ):
            continue
        changed_fields[field] = {
            name: digest(encoded(value[field])) if field in value else None
            for name, value in (("original_sha256", old_fields), ("replay_sha256", new_fields))
        }
    return {
        "scope": "November historical diagnostic and its selected physical replay",
        "source_revisions": {"original": od["source_revisions"], "replay": nd["source_revisions"]},
        "physical_artifacts": {
            key: {
                "original": digest(of[key]),
                "replay": digest(nf[key]),
                "identical": of[key] == nf[key],
            }
            for key in FILES
        },
        "mapping_metadata": {
            "identical": raw_old == raw_new,
            "original_sha256": digest(raw_old.encode()),
            "replay_sha256": digest(raw_new.encode()),
            "line_differences": []
            if raw_old == raw_new
            else list(difflib.unified_diff(raw_old.splitlines(), raw_new.splitlines(), n=0)),
        },
        "mapping_columns": {"original": cols_old, "replay": cols_new},
        "mappings": mappings,
        "suppression_columns": {"original": so, "replay": sn},
        "suppressions": suppression,
        "input_closures": {
            repo: {
                "original_count": len(oi.by_repo[repo]),
                "replay_count": len(ni.by_repo[repo]),
                "differences": dictionary_delta(oi.by_repo[repo], ni.by_repo[repo]),
            }
            for repo in oi.by_repo
        },
        "cas": cas_comparison(
            old_fields["cas_dispositions"],
            new_fields["cas_dispositions"],
            historic_cas,
            current_cas,
        ),
        "registry_retirement_sha256": REGISTRY_REQUEST,
        "other_manifest_field_differences": changed_fields,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "original", type=Path, help="archived generation.json next to both original products"
    )
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--replay-sha256")
    args = parser.parse_args()
    require(
        bool(args.replay) == bool(args.replay_sha256),
        "Specify both replay manifest and its selected digest",
    )
    original = physical(args.original, ORIGINAL, archived=True)
    if args.replay:
        value = compare(original, physical(args.replay, args.replay_sha256))
        value.update(original_manifest_sha256=ORIGINAL, replay_manifest_sha256=args.replay_sha256)
    else:
        checked = compare(original, original)
        require(
            not checked["other_manifest_field_differences"]
            and checked["cas"]["identical"]
            and checked["suppressions"]["byte_identical_after_verified_source_relocations"],
            "Original positive control is inconsistent",
        )
        value = {
            "scope": "Original November archive self-check only",
            "original_manifest_sha256": ORIGINAL,
            "physical_sha256": {k: digest(v) for k, v in original[2].items()},
            "cas": checked["cas"]["original"],
            "rows": checked["mappings"]["before_rows"],
            "suppressions": checked["suppressions"]["before_rows"],
            "input_counts": {
                repo: scope["original_count"] for repo, scope in checked["input_closures"].items()
            },
        }
    print(json.dumps(value, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
