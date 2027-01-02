"""Read scope-limited source-owner rulings for the unified ingredient comparison."""

import hashlib
import json
import re
from pathlib import Path

import yaml

PATH = Path("mappings/unified_source_owner_decisions.json")
FIELDS = {
    "source_label", "source_rows", "cohort_sha256", "decision", "review",
    "ledger_label", "rejected_id", "legacy_owner_id", "owner_record",
    "owner_sha256", "permanent_owner", "scientific_id",
}


def source_digest(path, record_id, field, index, component):
    data = json.dumps([path, record_id, field, index, component], sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def cohort_digest(digests):
    return hashlib.sha256("".join(h + "\n" for h in sorted(digests)).encode()).hexdigest()


def load_decisions(root, index):
    path = root / PATH
    if not path.exists():
        return {}
    if index.unreadable_records:
        raise ValueError("Cannot check permanent ownership with unreadable native records")
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate source decision key")
        return result

    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(raw, dict) or set(raw) != {"version", "decisions"} or raw["version"] != 1:
        raise ValueError(f"{path}: invalid source-owner document")
    if not isinstance(raw["decisions"], list) or not raw["decisions"]:
        raise ValueError(f"{path}: missing source-owner decisions")
    result = {}
    for row in raw["decisions"]:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError(f"{path}: invalid source-owner fields")
        if any(not isinstance(row[k], str) or row[k] != row[k].strip() or not row[k]
               for k in FIELDS - {"source_rows"}):
            raise ValueError(f"{path}: incomplete source-owner decision")
        name = row["source_label"]
        if (name in result or row["decision"] not in {"ABSTAIN", "PERMANENT_OWNER"}
                or row["rejected_id"] in (row["scientific_id"], row["legacy_owner_id"], row["permanent_owner"])
                or type(row["source_rows"]) is not int or row["source_rows"] < 1
                or not re.fullmatch(r"[0-9a-f]{64}", row["cohort_sha256"])
                or not re.fullmatch(r"MIM:[0-9]{7}", row["permanent_owner"])
                or not re.fullmatch(r"data/ingredients/(?:mapped|unmapped)/[^/\\]+\.yaml", row["owner_record"])):
            raise ValueError(f"{path}: invalid or duplicate decision for {name}")
        owner_path = root / row["owner_record"]
        owner_bytes = owner_path.read_bytes()
        if owner_path.is_symlink() or owner_path.resolve().parent != (
            root.resolve() / Path(row["owner_record"]).parent
        ) or hashlib.sha256(owner_bytes).hexdigest() != row["owner_sha256"]:
            raise ValueError(f"{name}: reviewed owner bytes differ")
        # The complete native corpus must give the permanent and retired IDs to
        # one and the same active record. A stale scientific ID cannot stand in
        # for this ownership check, including on the abstention branch.
        owners = [(data, record) for data, record in index.source_records
                  if data.get("mapping_status") != "REJECTED"
                  and (row["legacy_owner_id"] in (data.get("legacy_identifiers") or [])
                       or data.get("mim_id") == row["permanent_owner"])]
        if len(owners) != 1:
            raise ValueError(f"{name}: historical owner continuity is missing or ambiguous")
        owner, record = owners[0]
        if (owner.get("mim_id") != row["permanent_owner"]
                or owner.get("identifier") != row["scientific_id"]
                or row["legacy_owner_id"] not in (owner.get("legacy_identifiers") or [])):
            raise ValueError(f"{name}: historical owner continuity is missing or ambiguous")
        # The digested owner file must be the same record the native index found.
        if yaml.safe_load(owner_bytes) != owner:
            raise ValueError(f"{name}: reviewed file does not contain the indexed owner")
        if row["decision"] == "PERMANENT_OWNER" and (
            owner.get("mapping_status") != "MAPPED"
            or not index.allows_literal_claim(name, row["permanent_owner"], record)
        ):
            raise ValueError(f"{name}: positive source label lacks one active catalog owner")
        result[name] = row
    return result


def validate_groups(decisions, occurrences):
    for name, decision in decisions.items():
        info = occurrences.get(name, {})
        if (info.get("count") != decision["source_rows"]
                or info.get("cohort_sha256") != decision["cohort_sha256"]):
            raise ValueError(f"{name}: original source cohort differs from its reviewed scope")


def reviewed_row(name, info, decision):
    owner = decision["permanent_owner"] if decision["decision"] == "PERMANENT_OWNER" else ""
    return {
        "ingredient_name": name, "occurrence_count": info["count"],
        "example_media": "; ".join(info["example_media"]),
        "mim_id": "", "mim_record_id": owner,
        "mapping_status": "MIM_OWNER_ONLY" if owner else "SOURCE_ABSTAIN",
        "culturemech_term_id": "", "chebi_id": "", "cas_rn": "",
        "kg_microbe_node_id": "", "synonyms": "",
    }
