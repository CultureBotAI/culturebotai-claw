"""Replay one reviewed primary using its native owner and captured KG sources, MIM #1856, 2026-12-09."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory

CLAW = Path(__file__).resolve().parents[2]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mim", "kgm", "generation", "historical", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--subject", required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("reviewed_primary_builder", CLAW / "scripts/build_mim_ingredient_sssom.py")
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    api = native._PRIMARY_METHODS
    root = args.mim.resolve()
    controls = native.capture_beforeimages(api.control_paths(root))
    selection = api.discover(root, controls)
    snapshot = native.capture_beforeimages(set(controls) | selection.paths)
    enrollment = selection.load(snapshot, parse_review_bundle=native._load_producer("claw_record_review").parse_review_bundle)
    if set(enrollment.entries) != {args.subject}:
        raise ValueError("Canary requires exactly its declared reviewed subject")
    entry = enrollment.entries[args.subject]
    owner = root / entry.owner_path
    record = native._STABLE_PRODUCER.load_owner_record(snapshot[owner])
    generation = json.loads(args.generation.read_bytes())
    kg_raw = args.kgm.read_bytes()
    expected = [item["sha256"] for item in generation["source_inputs"]
                if item["path"].endswith("/mappings/kgmicrobe_unified_entity_mappings.sssom.tsv.gz")]
    if expected != [sha(kg_raw)]:
        raise ValueError("Historical KG source differs")
    historical = args.historical.read_bytes()
    if sha(historical) != next(item["sha256"] for item in generation["artifacts"] if item["role"] == "sssom"):
        raise ValueError("Historical generated artifact differs")
    subject_id = record["mim_id"]
    with TemporaryDirectory(prefix="claw-primary-kg-") as directory:
        frozen_kg = Path(directory) / "kg-source.tsv.gz"
        frozen_kg.write_bytes(kg_raw)
        rows = native._row_from_yaml(owner, {}, native.load_kgm_source_index(frozen_kg),
                                     native.load_kgm_labels(frozen_kg), generation["canonical_label_resolution"],
                                     record=record, owners=native.build_owner_index({subject_id: record}),
                                     stable_subject=subject_id,
                                     registry_objects=generation["registry_compatibility_objects"].get(subject_id, ()))
    before = dict(rows[0])
    if api._row_bytes(before, native.COLUMNS) not in historical.split(b"\n"):
        raise ValueError("Native primary projection differs from the archived physical row")
    siblings = [dict(item) for item in rows[1:]]
    enrollment.apply_owner(subject_id, owner, rows)
    args.output.mkdir(parents=True, exist_ok=False)
    candidate = args.output / "canary.sssom.tsv"
    native._write_sssom(rows, candidate, mim_prefix=None, reviewed_primary_methods=enrollment)
    reopened = candidate.read_bytes()
    enrollment.verify_tsv(reopened, native.COLUMNS)
    if rows[1:] != siblings or native.capture_beforeimages(snapshot) != snapshot:
        raise ValueError("A neighboring row or scientific input differs")
    native._check_producer_bindings()
    receipt = {"subject": subject_id, "scope": "single native owner projection; captured historical KG and ontology labels",
               "index_sha256": sha(controls[root / api.INDEX]), "contract_sha256": sha(controls[root / api.CONTRACT]),
               "original_sssom_sha256": sha(historical), "owner_sha256": sha(snapshot[owner]),
               "kg_source_sha256": sha(kg_raw), "generated_sha256": entry.generated_sha256,
               "reviewed_sha256": sha(json.dumps(rows[0], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()),
               "changed_fields": sorted(key for key in before if before[key] != rows[0][key]),
               "adjacent_rows_preserved": len(siblings), "review_inputs": len(selection.paths),
               "output_sha256": sha(reopened)}
    report = args.output / "canary.json"
    report.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(report.read_text())


if __name__ == "__main__":
    main()

