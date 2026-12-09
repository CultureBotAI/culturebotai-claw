"""Compare physical complete control/trial/historical TSVs for Claw #1396, 2026-12-09."""

import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path

from select_historical_primary_comparison import INDEX, READER, SCOPES
from stage_historical_primary_comparison import (
    CANONICAL,
    HISTORICAL,
    MANIFEST,
    body,
    checked,
    digest,
    persist,
)

CHANGES = {
    "MIM:0002144": ["confidence", "mapping_justification"],
    "MIM:0002202": ["comment", "confidence"],
}
OPERATOR = "031c49c98bdf6a640530cfc24192b43ca81f79e2"
REVIEW_SOURCE = "1d20fd4448fc61f10b62c106cd1b0337804605d2"
MIXED_INDEX_SHA = "ddb622b8166f164a54cc4eea02c777d6ef82befd322571e05be6ff6f6ae08591"
APPROVED_ROW_SHA = {
    "MIM:0002144": "196848688d7a16bcf53dbfccbf45d39e55769891639f1628a2908096ad136a84",
    "MIM:0002202": "cb170bb7f7d8a05961315039a968188f0cc66ffb89338dc0d5e6a5beaddf81fb",
}


def verify_approval_scope(control_claw, trial_claw, review_source, index_sha, output_digests):
    """Select this operator and the two complete rows signed in its MIM source."""
    if (
        control_claw != OPERATOR
        or trial_claw != OPERATOR
        or review_source != REVIEW_SOURCE
        or index_sha != MIXED_INDEX_SHA
        or output_digests != APPROVED_ROW_SHA
    ):
        raise ValueError(
            "Operator, historical review source, mixed index or approved result differs"
        )


def semantic(row):
    return digest(
        json.dumps(row, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    )


def physical(table):
    manifest_path = table.with_suffix(table.suffix + ".manifest.json")
    raw = table.read_bytes()
    marker = manifest_path.read_bytes()
    meta = json.loads(marker)
    if meta["identity_mode"] != "stable" or meta["external_sssom_validation"] != "passed":
        raise ValueError("Expected a validated complete native generation")
    expected = {p.resolve() for p in (table, table.with_name("suppressed_aliases.tsv"))}
    actual = {Path(item["path"]): item["sha256"] for item in meta["artifacts"]}
    if set(actual) != expected or len(actual) != len(meta["artifacts"]):
        raise ValueError("Unexpected physically registered output paths")
    suppression = checked(
        table.with_name("suppressed_aliases.tsv").resolve(),
        actual[table.with_name("suppressed_aliases.tsv").resolve()],
    )
    if digest(raw) != actual[table.resolve()]:
        raise ValueError("Physical ordinary TSV differs from its own source manifest")
    header, rows = body(raw)
    records = list(
        csv.DictReader(io.StringIO((header[-1] + b"".join(rows)).decode()), delimiter="\t")
    )
    if any(None in row or None in row.values() for row in records) or len(rows) != len(records):
        raise ValueError("Malformed or multiline physical native row")
    return meta, digest(marker), raw, rows, records, header[-1], suppression


def source_owners(meta):
    files = {item["path"]: item["sha256"] for item in meta["source_inputs"]}
    result = {}
    for name, subject in meta["owner_subjects"].items():
        relative = Path(*Path(name).parts[-4:])
        if relative.parent.as_posix() not in {
            "data/ingredients/mapped",
            "data/ingredients/unmapped",
        }:
            raise ValueError("Unexpected native owner path")
        result[subject] = [relative.as_posix(), files[name]]
    if len(result) != 3368 or len(meta["owner_subjects"]) != len(result):
        raise ValueError("Expected all separately registered historical owners")
    return result


def comparison(x, y):
    first, second = Counter(x), Counter(y)
    return {
        "exact_rows_in_both": sum((first & second).values()),
        "only_in_historical_multiset": sum((first - second).values()),
        "only_in_diagnostic_multiset": sum((second - first).values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("historical", "control", "trial", "mim", "selection", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    a, b, t = [physical(path.resolve()) for path in (args.historical, args.control, args.trial)]
    original, control, selected = a[0], b[0], t[0]
    selection = json.loads(args.selection.read_bytes())
    if (
        a[1] != MANIFEST
        or digest(a[2]) != HISTORICAL
        or len(a[3]) != 3543
        or b[5] != t[5]
        or a[5] != b[5]
        or a[3] != b[3]
        or len(b[3]) != len(t[3])
        or b[6] != t[6]
        or source_owners(original) != source_owners(control)
        or source_owners(control) != source_owners(selected)
        or control["reviewed_primary_methods"]
        or set(selected["reviewed_primary_methods"]) != set(SCOPES)
    ):
        raise ValueError(
            "Native source, heading, control roster, suppressions or enrollment differs"
        )
    root = args.mim.resolve()
    evidence = {str(root / name): pin for name, pin in selection["selected_evidence_files"].items()}
    inputs = [{i["path"]: i["sha256"] for i in m["source_inputs"]} for m in (control, selected)]
    left, right = inputs
    diffs = {path for path in set(left) | set(right) if left.get(path) != right.get(path)}
    if (
        diffs != evidence.keys()
        or any(right.get(path) != pin for path, pin in evidence.items())
        or right[str(root / INDEX)] != selection["rehearsal_v3_index_sha256"]
        or right[str(root / READER)] != selection["native_consumer_sha256"]
        or left[str(root / CANONICAL)]
        != "e7600046572c0b8ed51c208419bf03c032087202d6371939b79f15cde1b9dd6e"
        or control["cas_dispositions"]
        or selected["cas_dispositions"]
        or control["registry_retirement_proposal"]
        or selected["registry_retirement_proposal"]
        or control["source_revisions"]["claw"] != selected["source_revisions"]["claw"]
        or len({m["source_revisions"]["kg_microbe"] for m in (control, selected, original)}) != 1
        or selected["source_revisions"]["mim"] != selection["private_mim_revision"]
        or control["source_revisions"]["mim"] != selection["historical_mim_revision"]
    ):
        raise ValueError(
            "The matched comparison differs outside its selected control/evidence inputs"
        )
    changes = {}
    for n, (before, after) in enumerate(zip(b[4], t[4], strict=True), 1):
        if b[3][n - 1] == t[3][n - 1]:
            continue
        mid = before["subject_id"]
        if mid not in SCOPES or mid in changes:
            raise ValueError("Additional or duplicated complete row change")
        proof = selected["reviewed_primary_methods"][mid]
        fields = sorted(k for k in before if before[k] != after[k])
        if (
            fields != CHANGES[mid]
            or before not in a[4]
            or semantic(before) != proof["generated_sha256"]
            or after != proof["reviewed_row"]
            or proof["correction_scope"] != SCOPES[mid]
        ):
            raise ValueError(
                "Selected change differs from the archived row or the native selected complete claim"
            )
        changes[mid] = {
            "position": n,
            "historical_position": a[4].index(before) + 1,
            "cells": fields,
            "original_row_sha256": semantic(before),
            "corrected_row_sha256": semantic(after),
        }
    if set(changes) != set(CHANGES):
        raise ValueError("Both distinct complete changes are required")
    verify_approval_scope(
        control["source_revisions"]["claw"],
        selected["source_revisions"]["claw"],
        selection["upstream_mim_revision"],
        right[str(root / INDEX)],
        {mid: item["corrected_row_sha256"] for mid, item in changes.items()},
    )
    report = {
        "scope": "Private complete historical owner generation with a common diagnostic compatibility view",
        "historical_reference": {
            "rows": len(a[3]),
            "sha256": HISTORICAL,
            "header_and_ordered_data_sha256": digest(a[5] + b"".join(a[3])),
            "native_manifest_sha256": MANIFEST,
            "canonical_rows": 3014,
            "original_cas_dispositions": len(original["cas_dispositions"]["content"]["entries"]),
        },
        "historical_vs_diagnostic_control": comparison(a[3], b[3]),
        "historical_vs_diagnostic_trial": comparison(a[3], t[3]),
        "diagnostic_rows": len(b[3]),
        "control_sssom_sha256": digest(b[2]),
        "trial_sssom_sha256": digest(t[2]),
        "control_manifest_sha256": b[1],
        "trial_manifest_sha256": t[1],
        "common_suppression_sha256": digest(b[6]),
        "byte_identical_other_rows": len(t[3]) - len(changes),
        "changed_complete_rows": changes,
        "ordinary_claw_revision": selected["source_revisions"]["claw"],
        "kg_revision": selected["source_revisions"]["kg_microbe"],
        "registered_owner_preimages": len(source_owners(control)),
        "common_diagnostic_canonical_rows": 3004,
        "original_cas_votes_applied": 0,
        "publication_decisions_added": 0,
        "source_admissions": 0,
    }
    persist(args.output.absolute(), (json.dumps(report, indent=2, sort_keys=True) + "\n").encode())


if __name__ == "__main__":
    main()
