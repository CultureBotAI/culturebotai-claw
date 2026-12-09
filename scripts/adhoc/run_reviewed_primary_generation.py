"""Run ordinary stable Claw main with archived provider labels, MIM #1856, 2026-12-09."""

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

CLAW = Path(__file__).resolve().parents[2]


def physical_rows(path):
    metadata = json.loads(path.with_suffix(path.suffix + ".manifest.json").read_bytes())
    if metadata["external_sssom_validation"] != "passed" or metadata["identity_mode"] != "stable":
        raise ValueError("Expected a complete validated stable generation")
    for artifact in metadata["artifacts"]:
        if hashlib.sha256(Path(artifact["path"]).read_bytes()).hexdigest() != artifact["sha256"]:
            raise ValueError("Artifact differs from ordinary native generation")
    body = [line for line in path.read_bytes().splitlines() if not line.startswith(b"#")]
    return metadata, body


def compare(before, after):
    baseline, original = physical_rows(before)
    selected, current = physical_rows(after)
    def owner_inputs(meta):
        inputs = {entry["path"]: entry["sha256"] for entry in meta["source_inputs"]}
        return {subject: inputs[path] for path, subject in meta["owner_subjects"].items()}

    if (baseline["reviewed_primary_methods"] or len(selected["reviewed_primary_methods"]) != 1
            or owner_inputs(baseline) != owner_inputs(selected)
            or len(original) != len(current) or original[0] != current[0]
            or before.with_name("suppressed_aliases.tsv").read_bytes()
            != after.with_name("suppressed_aliases.tsv").read_bytes()):
        raise ValueError("Canary enrollment, row inventory, columns or suppressions changed")
    owner, proof = next(iter(selected["reviewed_primary_methods"].items()))
    changed = [(a, b) for a, b in zip(original[1:], current[1:], strict=True) if a != b]
    if len(changed) != 1:
        raise ValueError("Expected exactly one changed data row in the whole candidate")
    keys = current[0].decode().split("\t")
    old, new = (dict(zip(keys, line.decode().split("\t"), strict=True)) for line in changed[0])
    fields = sorted(key for key in keys if old[key] != new[key])
    if fields != ["confidence", "mapping_justification"] or new != proof["reviewed_row"]:
        raise ValueError("Complete changed row or its field set differs from the reviewed assertion")
    receipt = {
        "scope": "Registered owner prefix and only the enrolled subject's historical compatibility rows",
        "baseline_sha256": hashlib.sha256(before.read_bytes()).hexdigest(),
        "reviewed_sha256": hashlib.sha256(after.read_bytes()).hexdigest(),
        "suppression_sha256": hashlib.sha256(after.with_name("suppressed_aliases.tsv").read_bytes()).hexdigest(),
        "source_owners": len(selected["owner_subjects"]), "rows": len(current) - 1,
        "byte_identical_other_rows": len(current) - 2, "changed_fields": fields, "subject": owner,
        "baseline_claw_revision": baseline["source_revisions"]["claw"],
        "reviewed_claw_revision": selected["source_revisions"]["claw"],
        "primary_method_evidence": proof["generated_sha256"],
    }
    result = after.with_name("primary-method-comparison.json")
    with result.open("x") as handle:
        handle.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(result.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mim", "kg", "label-generation", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--label-generation-sha256", required=True)
    parser.add_argument("--compare-to", type=Path)
    args, native_flags = parser.parse_known_args()
    mim = args.mim.resolve()
    os.environ["MEDIAINGREDIENTMECH_ROOT"] = str(mim)
    os.environ["KGMICROBE_ROOT"] = str(args.kg.resolve())
    os.environ["OPENCLAW_WORKSPACE"] = str(args.output.resolve().parent / "workspace")
    spec = importlib.util.spec_from_file_location("reviewed_primary_builder", CLAW / "scripts/build_mim_ingredient_sssom.py")
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    raw = args.label_generation.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.label_generation_sha256:
        raise ValueError("Archived generation/label input differs")
    labels = json.loads(raw)["canonical_label_resolution"]

    def recorded(ids, **kwargs):
        return {key: labels[key] for key in ids if key in labels}

    native._load_chebi_labels = recorded
    native._load_ols_labels = recorded
    native.SSSOM_BIN = str(Path(sys.executable).with_name("sssom"))
    stable_contract = mim / "src/mediaingredientmech/stable_ids.py"
    sys.argv = ["build_mim_ingredient_sssom.py", "--identity-mode", "stable",
                "--mim-stable-id-contract-sha256", hashlib.sha256(stable_contract.read_bytes()).hexdigest(),
                "--no-preserve-validation", "--output", str(args.output.resolve()), *native_flags]
    native.main()
    if args.compare_to:
        compare(args.compare_to, args.output)


if __name__ == "__main__":
    main()

