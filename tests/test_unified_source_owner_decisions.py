"""Conserve the source group, historical veto and permanent-only projection."""

import hashlib
import json

import pytest
import yaml

from scripts import build_unified_ingredient_mapping as builder
from scripts import unified_source_owners as scope


def inputs(root):
    owner_file = "data/ingredients/mapped/owner.yaml"
    owner = root / owner_file
    owner.parent.mkdir(parents=True)
    owner.write_text(yaml.safe_dump({
        "identifier": "cas:17830-18-1", "mim_id": "MIM:0001234",
        "mapping_status": "MAPPED", "preferred_term": "Reviewed form",
        "legacy_identifiers": ["kgmicrobe.compound:old"],
        "synonyms": [{"synonym_text": "Alternate spelling", "synonym_type": "EXACT_SYNONYM"}],
        "chemical_properties": {"cas_rn": "17830-18-1"},
    }))
    component = {"preferred_term": "Reviewed form", "term": {"id": "CHEBI:123"}}
    source = root / "data/normalized_yaml/a.yaml"
    source.parent.mkdir(parents=True)
    source.write_text(yaml.safe_dump({"id": "CM:one", "ingredients": [component]}))
    ledger = root / builder.REJECTIONS_PATH
    ledger.parent.mkdir()
    ledger.write_text("ingredient_name\trejected_id\tmim_id\treason\n"
                      "Reviewed form\tCHEBI:123\tkgmicrobe.compound:old\tParent excluded\n")
    decision = {
        "source_label": "Reviewed form", "ledger_label": "Reviewed form", "source_rows": 1,
        "cohort_sha256": scope.cohort_digest([scope.source_digest(
            "a.yaml", "CM:one", "ingredients", 0, component)]),
        "decision": "PERMANENT_OWNER", "review": "review-1",
        "legacy_owner_id": "kgmicrobe.compound:old", "scientific_id": "cas:17830-18-1",
        "permanent_owner": "MIM:0001234", "rejected_id": "CHEBI:123",
        "owner_record": owner_file, "owner_sha256": hashlib.sha256(owner.read_bytes()).hexdigest(),
    }
    return decision, source


def build(root, decision):
    (root / scope.PATH).write_text(json.dumps({"version": 1, "decisions": [decision]}))
    indexes = builder.load_mim_index(root)
    decisions = scope.load_decisions(root, indexes[0])
    rejections = builder.load_mapping_rejections(root, indexes[0], decisions=decisions)
    groups = builder.scan_culturemech(root, decision_names=decisions)
    return builder.build_unified_rows(groups, *indexes, rejections, decisions=decisions), rejections


@pytest.mark.parametrize("ruling,owner", [("ABSTAIN", ""), ("PERMANENT_OWNER", "MIM:0001234")])
def test_projection_keeps_original_wide_veto_and_no_external_identity(tmp_path, ruling, owner):
    decision, _ = inputs(tmp_path)
    decision["decision"] = ruling
    rows, rejections = build(tmp_path, decision)
    assert rows[0]["mim_id"] == owner and rows[0]["occurrence_count"] == 1
    assert all(rows[0][k] == "" for k in ("kg_microbe_node_id", "synonyms", "chebi_id",
                                           "culturemech_term_id", "cas_rn"))
    assert ("cas:17830-18-1", "CHEBI:123") in rejections
    assert ("kgmicrobe.compound:old", "CHEBI:123") in rejections


@pytest.mark.parametrize("change", ["source", "coordinate", "count", "owner", "ledger", "duplicate"])
def test_stale_or_ambiguous_scope_refuses_generation(tmp_path, change):
    decision, source = inputs(tmp_path)
    if change == "source":
        contents = yaml.safe_load(source.read_text())
        contents["ingredients"][0]["note"] = "different source descriptor"
        source.write_text(yaml.safe_dump(contents))
    elif change == "coordinate":
        source.rename(source.with_name("b.yaml"))
    elif change == "count":
        decision["source_rows"] += 1
    elif change == "owner":
        decision["owner_sha256"] = "0" * 64
    elif change == "ledger":
        decision["legacy_owner_id"] = "kgmicrobe.compound:unknown"
    else:
        owner = tmp_path / decision["owner_record"]
        owner.with_name("competing.yaml").write_bytes(owner.read_bytes())
    with pytest.raises(ValueError):
        build(tmp_path, decision)


def test_unresolved_raw_claimant_permits_only_abstention(tmp_path):
    decision, _ = inputs(tmp_path)
    other = tmp_path / "data/ingredients/unmapped/other.yaml"
    other.parent.mkdir(parents=True)
    other.write_text(yaml.safe_dump({
        "mim_id": "MIM:0009999", "identifier": "UNMAPPED_123", "mapping_status": "UNMAPPED",
        "preferred_term": "Other spelling",
        "synonyms": [{"synonym_text": decision["source_label"], "synonym_type": "RAW_TEXT"}],
    }))
    with pytest.raises(ValueError, match="one active catalog owner"):
        build(tmp_path, decision)
    decision["decision"] = "ABSTAIN"
    rows, _ = build(tmp_path, decision)
    assert rows[0]["mim_id"] == ""


def test_unowned_literal_cannot_borrow_a_genuine_catalog_owner(tmp_path):
    decision, _ = inputs(tmp_path)
    decision["source_label"] = "Unreviewed spelling"
    with pytest.raises(ValueError, match="one active catalog owner"):
        build(tmp_path, decision)


def test_conflicting_duplicate_key_is_refused_before_any_resolution(tmp_path):
    decision, _ = inputs(tmp_path)
    raw = json.dumps({"version": 1, "decisions": [decision]})
    (tmp_path / scope.PATH).write_text(raw.replace('"decision": "PERMANENT_OWNER"',
        '"decision": "ABSTAIN", "decision": "PERMANENT_OWNER"'))
    with pytest.raises(ValueError, match="duplicate source decision"):
        scope.load_decisions(tmp_path, builder.load_mim_index(tmp_path)[0])
