"""Stage frozen historical owners and a common compatibility view for Claw #1396, 2026-12-09."""

import argparse
import csv
import hashlib
import io
import json
import shutil
import subprocess
from pathlib import Path

ORIGINAL = "7bcc5a5b156b4117970b76ed6cb617e7b3c89a6e"
MANIFEST = "86754be99eaf3b0d6f2f74c4e1720c842a8a2d6bbad631fb7b5c0bde057ce0e6"
CANONICAL = "mappings/ingredient_mappings.sssom.tsv"
CANONICAL_SHA = "3d9f1ac412209266034319542f225918b78b4e6a8e0658b53ee0689b4fb4dafe"
HISTORICAL = "a8928a885c5dd9f0cd3620c28bd502bdf41ae2e826e5aa83b0767f27f25de670"
DOCS = ".temp/current-source-diagnostics-7bcc5a5b-20261126-v1"
CLAIMS = "fa167316cc8208e8b950d5108e172d46bbcfc725f2886c787ce7155c6793c14b"
RETIREMENT = "80ab90b0ff326768ffe62d16989d92a1b9eab633981119f97b2e4095402697dc"
INPUTS = (
    "src/mediaingredientmech/stable_ids.py",
    "src/mediaingredientmech/additional_mappings.py",
    "data/ids/mim_id_registry.tsv",
    "data/ids/mim_id_lifecycle.tsv",
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def checked(path, pin):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Expected physical input {path}")
    raw = path.read_bytes()
    if digest(raw) != pin:
        raise ValueError(f"Historical input differs: {path}")
    return raw


def persist(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(raw)
    if path.read_bytes() != raw:
        raise ValueError(f"Persisted source differs: {path}")


def body(raw):
    lines = raw.splitlines(keepends=True)
    header = next(i for i, line in enumerate(lines) if not line.startswith(b"#"))
    return lines[: header + 1], lines[header + 1 :]


def compatibility(root, baseline):
    original = checked(root / CANONICAL, CANONICAL_SHA)
    retirement = json.loads(checked(root / DOCS / "PROPOSAL.json", RETIREMENT))
    cas = json.loads(checked(root / DOCS / "CLAIMS.json", CLAIMS))
    if (
        cas != baseline["cas_dispositions"]["content"]
        or cas["head"] != ORIGINAL
        or retirement != baseline["registry_retirement_proposal"]["content"]
    ):
        raise ValueError("Historical selections differ from complete native generation")
    header, lines = body(original)
    records = csv.DictReader(io.StringIO((header[-1] + b"".join(lines)).decode()), delimiter="\t")
    wanted = {
        entry["row_position"]: entry["row"] for entry in retirement["entries"] + cas["entries"]
    }
    if (
        set(wanted) != {953, 1266, 1413, 1487, 1548, 1841, 1868, 2173, 2487, 2604}
        or len(lines) != 3014
    ):
        raise ValueError("Frozen whole-table roster differs")
    exclusions = {}
    for index, record in enumerate(records, 1):
        if index in wanted:
            if record != wanted[index]:
                raise ValueError(f"Complete selected row differs at {index}")
            exclusions[index] = digest(lines[index - 1])
    if set(exclusions) != set(wanted):
        raise ValueError("Did not read every original selected row")
    return b"".join(
        header + [line for i, line in enumerate(lines, 1) if i not in wanted]
    ), exclusions


def git(root, *args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", "-C", str(root), *args],
        text=True,
    ).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("manifest", "historical-tsv", "mim", "destination", "receipt"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument(
        "--canary",
        action="store_true",
        help="Stage only the enrolled Rifamycin owner on the same path",
    )
    args = parser.parse_args()
    root, target = args.mim.resolve(strict=True), args.destination.absolute()
    if target != target.resolve() or target.is_relative_to(root) or root.is_relative_to(target):
        raise ValueError("Require a separate physical destination")
    if git(root, "rev-parse", "HEAD") != ORIGINAL or git(
        root, "rev-parse", "--show-toplevel"
    ) != str(root):
        raise ValueError("Unexpected original historical checkout")
    baseline = json.loads(checked(args.manifest.resolve(), MANIFEST))
    original_output = checked(args.historical_tsv.resolve(), HISTORICAL)
    if len(body(original_output)[1]) != 3543:
        raise ValueError("Historical physical output count differs")
    lookup = {Path(row["path"]): row["sha256"] for row in baseline["source_inputs"]}
    owners = {Path(name): mid for name, mid in baseline["owner_subjects"].items()}
    if len(owners) != 3368 or len(set(owners.values())) != len(owners):
        raise ValueError("Original owner inventory differs")
    selected = {p: mid for p, mid in owners.items() if not args.canary or mid == "MIM:0002202"}
    if len(selected) != (1 if args.canary else 3368):
        raise ValueError("Invalid material sample size")
    raw, exclusions = compatibility(root, baseline)
    target.mkdir(parents=False, exist_ok=False)
    if not (root / ".git").is_dir() or (root / ".git").is_symlink():
        raise ValueError("Original needs independent physical Git metadata")
    shutil.copytree(root / ".git", target / ".git", symlinks=True)
    if (
        git(target, "rev-parse", "--show-toplevel") != str(target)
        or git(target, "rev-parse", "HEAD") != ORIGINAL
    ):
        raise ValueError("Private Git root is not isolated")
    for name in INPUTS:
        source = root / name
        persist(target / name, checked(source, lookup[source]))
    owner_pins = {}
    for source, mid in sorted(selected.items()):
        rel = source.relative_to(root)
        if rel.parent.as_posix() not in {"data/ingredients/mapped", "data/ingredients/unmapped"}:
            raise ValueError("Historical owner lies outside native material inventory")
        persist(target / rel, checked(source, lookup[source]))
        owner_pins[str(rel)] = [mid, lookup[source]]
    persist(target / CANONICAL, raw)
    receipt = {
        "scope": "Separate private diagnostic input. All historical CAS and registry votes belong to the original source.",
        "historical_head": ORIGINAL,
        "historical_manifest_sha256": MANIFEST,
        "original_generation_sha256": HISTORICAL,
        "original_generation_rows": 3543,
        "original_canonical_sha256": CANONICAL_SHA,
        "original_canonical_rows": 3014,
        "excluded_whole_row_physical_sha256": exclusions,
        "diagnostic_canonical_rows": 3004,
        "diagnostic_canonical_sha256": digest(raw),
        "owners": len(owner_pins),
        "owner_path_id_sha256_map_digest": digest(
            json.dumps(owner_pins, sort_keys=True, separators=(",", ":")).encode()
        ),
        "seven_cas_claims_sha256": CLAIMS,
        "retirement_proposal_sha256": RETIREMENT,
        "source_admissions": 0,
        "previous_CAS_votes_applied": 0,
        "publication_changes": 0,
    }
    persist(
        args.receipt.absolute(), (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()
    )


if __name__ == "__main__":
    main()
