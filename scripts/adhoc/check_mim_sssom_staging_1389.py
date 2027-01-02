"""Measure physical stable-generator inputs and compare the scoped native outputs for #1389, 2026-12-09."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

BUILDER = "scripts/build_mim_ingredient_sssom.py"
KG = "kgmicrobe_unified_entity_mappings.sssom.tsv.gz"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_manifest(path, expected):
    raw = path.read_bytes()
    require(digest(raw) == expected, "Unexpected native generation manifest")
    value = json.loads(raw)
    require(
        value["identity_mode"] == "stable" and value["external_sssom_validation"] == "passed",
        "Require a validated stable generation",
    )
    return value


def measure(manifest, archived_mim_root=None):
    """Stream original bytes in bounded memory and verify the captured absent inputs too."""
    rows = manifest["source_inputs"]
    indexed = {Path(row["path"]): row["sha256"] for row in rows}
    require(len(indexed) == len(rows), "Repeated source input")
    kg_paths = [path for path in indexed if path.name == KG]
    require(len(kg_paths) == 1, "Expected one selected KG input")
    captured = present = staged = 0
    recovered = None
    for path, expected in indexed.items():
        if expected is None:
            require(not os.path.lexists(path), f"Previously absent input appeared: {path}")
            continue
        hasher, size = hashlib.sha256(), 0
        with path.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                hasher.update(block)
                size += len(block)
        if (
            archived_mim_root
            and path == archived_mim_root / "mappings/ingredient_mappings.sssom.tsv"
            and hasher.hexdigest() != expected
        ):
            revision = manifest["source_revisions"]["mim"]
            archived = subprocess.check_output(
                [
                    "git",
                    "-C",
                    str(archived_mim_root),
                    "show",
                    revision + ":mappings/ingredient_mappings.sssom.tsv",
                ]
            )
            require(
                digest(archived) == expected,
                "Recorded Git revision lacks the historical canonical beforeimage",
            )
            recovered = {
                "source": "mappings/ingredient_mappings.sssom.tsv",
                "git_revision": revision,
                "live_sha256": hasher.hexdigest(),
                "recorded_git_blob_sha256": expected,
            }
            size = len(archived)
        else:
            require(hasher.hexdigest() == expected, f"Captured input differs: {path}")
        captured += size
        present += 1
        if path == kg_paths[0]:
            staged = size
    result = {
        "captured_paths": len(indexed),
        "present_files": present,
        "captured_bytes": captured,
        "stable_path_input_bytes": staged,
        "kg_source_sha256": indexed[kg_paths[0]],
    }
    if recovered:
        result["canonical_beforeimage_from_recorded_git_revision"] = recovered
    return result


def normalized(manifest, root, outputs):
    """Normalize only machine-specific locations and the independently authenticated changed builder."""

    def relative(name):
        path = Path(name)
        return "$CLAW/" + str(path.relative_to(root)) if path.is_relative_to(root) else name

    producer = manifest.pop("source_revisions")["claw"]
    identity = str(root / BUILDER)
    captured_builder = manifest["producer_import_snapshot"][identity]
    committed = subprocess.check_output(["git", "-C", str(root), "show", producer + ":" + BUILDER])
    require(
        digest(committed) == captured_builder, "Builder differs from its recorded operator commit"
    )

    def index(rows):
        result = {}
        for name, pin in rows:
            key = relative(name)
            require(key not in result, "Duplicate input in native manifest")
            if name == identity:
                require(pin == captured_builder, "Builder input disagrees with its import snapshot")
                pin = "$VERIFIED_BUILDER"
            result[key] = pin
        return result

    manifest["source_inputs"] = index(
        (item["path"], item["sha256"]) for item in manifest["source_inputs"]
    )
    manifest["producer_import_snapshot"] = index(manifest["producer_import_snapshot"].items())
    expected = {"sssom": "candidate.sssom.tsv", "suppressed_aliases": "suppressed_aliases.tsv"}
    require(len(manifest["artifacts"]) == len(expected), "Different native product count")
    for item in manifest["artifacts"]:
        product = outputs / expected.pop(item["role"])
        require(
            product == Path(item["path"]) and digest(product.read_bytes()) == item["sha256"],
            "Native output path or digest differs",
        )
        item["path"] = product.name
    require(not expected, "Missing native product")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--compare-sha256")
    parser.add_argument("--operator", type=Path)
    parser.add_argument("--compare-operator", type=Path)
    parser.add_argument(
        "--archived-mim-root",
        type=Path,
        help="measure a previously published canonical file from its exact historical Git beforeimage",
    )
    args = parser.parse_args()
    original = read_manifest(args.manifest, args.sha256)
    report = {
        "footprint": measure(original, args.archived_mim_root),
        "manifest_sha256": args.sha256,
    }
    options = [args.compare, args.compare_sha256, args.operator, args.compare_operator]
    if any(options):
        require(
            all(options),
            "Both manifests and both physical operator roots are required for comparison",
        )
        updated = read_manifest(args.compare, args.compare_sha256)
        report["comparison_footprint"] = measure(updated)
        report["comparison_manifest_sha256"] = args.compare_sha256
        for key in ("mim", "kg_microbe"):
            require(
                original["source_revisions"][key] == updated["source_revisions"][key],
                f"Different source revision: {key}",
            )
        require(
            set(original["source_revisions"])
            == set(updated["source_revisions"])
            == {"mim", "kg_microbe", "claw"},
            "Unexpected native source revision roster",
        )
        before = normalized(original, args.operator.resolve(), args.manifest.resolve().parent)
        after = normalized(updated, args.compare_operator.resolve(), args.compare.resolve().parent)
        require(
            before == after,
            "Native manifests differ beyond the operator revision, source and output paths",
        )
        report["verified_artifacts"] = before["artifacts"]
        report["emitted_rows"] = before["emitted_rows"]
        report["stable_owners"] = len(before["owner_subjects"])
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
