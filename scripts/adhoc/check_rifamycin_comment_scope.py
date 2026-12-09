"""Check a frozen Rifamycin proposal against its native Claw preimage, MIM #1913, 2026-12-09."""

import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from kg_microbe_utils import reviewed_primary_methods as primary  # noqa: E402

MIM_REVISION = "661541cea3a7ffe5cb9cd409be1683a20fdc0a8b"
FOLDER = "reports/successor_sssom_20261208/chemical-comment-proposals/"
PROPOSAL_SHA = "b6069404e39d8003856e501c7fff7f52a89311475b535ab41d994d016f77bb23"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def row_sha(row):
    return sha(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(mim, generation):
    def blob(name):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", str(mim), "cat-file",
                                        "blob", f"{MIM_REVISION}:{FOLDER}{name}"])

    raw = blob("rifamycin-no-confidence.json")
    require(sha(raw) == PROPOSAL_SHA, "Rifamycin proposal differs")
    proposal = json.loads(raw)
    historical = generation.read_bytes()
    require(sha(historical) == proposal["historical_generation_sha256"], "Historical table differs")
    reader = csv.DictReader((line for line in io.StringIO(historical.decode()) if not line.startswith("#")),
                            delimiter="\t")
    rows = list(reader)
    position = proposal["historical_generation_position"]
    before = rows[position - 1]
    proposed = proposal["proposed_row"]
    require(tuple(reader.fieldnames) == primary.NATIVE_COLUMNS and len(rows) == 3543
            and before["subject_id"] == proposed["subject_id"] == "MIM:0002202"
            and row_sha(before) == proposal["historical_replacement_sha256"]
            and row_sha(proposed) == proposal["proposed_row_sha256"]
            and proposal["archived_disposition"] == "WITHHOLD" and proposal["release_approval"] is False,
            "Original, proposed or archived row identity differs")
    primary.verify_combined_proposal(raw, PROPOSAL_SHA, row_sha(before), proposed)
    primary.verify_field_change(primary.COMMENT_WITHOUT_CONFIDENCE, before, proposed)
    artifact = blob("rifamycin-no-confidence.tsv")
    require(sha(artifact) == proposal["proposed_tsv_sha256"] and artifact.splitlines() ==
            ["\t".join(primary.NATIVE_COLUMNS).encode(), primary._row_bytes(proposed, primary.NATIVE_COLUMNS)],
            "Complete serialized proposal differs")
    return {
        "scope": "one frozen primary-row field check before selector enrollment",
        "mim_proposal_revision": MIM_REVISION, "proposal_sha256": sha(raw),
        "historical_sssom_sha256": sha(historical), "historical_rows": len(rows),
        "historical_generation_position": position, "subject_id": before["subject_id"],
        "source_row_sha256": row_sha(before), "candidate_row_sha256": row_sha(proposed),
        "candidate_tsv_sha256": sha(artifact), "changed_fields": sorted(k for k in before if before[k] != proposed[k]),
        "archived_disposition": proposal["archived_disposition"], "enrollments_added": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mim", "generation", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    result = (json.dumps(check(args.mim, args.generation), indent=2, sort_keys=True) + "\n").encode()
    with args.output.open("xb") as stream:
        stream.write(result)
    require(args.output.read_bytes() == result, "Persisted canary receipt differs")
    print(sha(result))
