"""Conserve the source group, historical veto and permanent-only projection."""

import csv
import hashlib
import json
import sys

import pytest
import yaml
from test_unified_mapping_owner_references import PIN, install

from scripts import build_unified_ingredient_mapping as builder
from scripts import unified_source_owners as scope


def inputs(root, *, other=None, label="Reviewed form"):
    owner_file = "data/ingredients/mapped/owner.yaml"
    owner = root / owner_file
    records = {owner_file: {
        "identifier": "cas:17830-18-1", "mim_id": "MIM:0000001",
        "mapping_status": "MAPPED", "preferred_term": label,
        "legacy_identifiers": ["kgmicrobe.compound:old"],
        "synonyms": [{"synonym_text": "Alternate spelling", "synonym_type": "EXACT_SYNONYM"}],
        "chemical_properties": {"cas_rn": "17830-18-1"},
    }}
    if other is not None:
        records["data/ingredients/unmapped/other.yaml"] = other
    install(root, records)
    component = {"preferred_term": label, "term": {"id": "CHEBI:123"}}
    source = root / "data/normalized_yaml/a.yaml"
    source.parent.mkdir(parents=True)
    source.write_text(yaml.safe_dump({"id": "CM:one", "ingredients": [component]}))
    ledger = root / builder.REJECTIONS_PATH
    ledger.parent.mkdir()
    ledger.write_text("ingredient_name\trejected_id\tmim_id\treason\n"
                      f"{label}\tCHEBI:123\tkgmicrobe.compound:old\tParent excluded\n")
    decision = {
        "source_label": label, "ledger_label": label, "source_rows": 1,
        "cohort_sha256": scope.cohort_digest([scope.source_digest(
            "a.yaml", "CM:one", "ingredients", 0, component)]),
        "decision": "PERMANENT_OWNER", "review": "review-1",
        "legacy_owner_id": "kgmicrobe.compound:old", "scientific_id": "cas:17830-18-1",
        "permanent_owner": "MIM:0000001", "rejected_id": "CHEBI:123",
        "owner_record": owner_file, "owner_sha256": hashlib.sha256(owner.read_bytes()).hexdigest(),
    }
    return decision, source


def build(root, decision):
    (root / scope.PATH).write_text(json.dumps({"version": 1, "decisions": [decision]}))
    indexes = builder.load_mim_index(root, native_contract_sha256=PIN)
    decisions = scope.load_decisions(root, indexes[0])
    rejections = builder.load_mapping_rejections(root, indexes[0], decisions=decisions)
    groups = builder.scan_culturemech(root, decision_names=decisions)
    return builder.build_unified_rows(groups, *indexes, rejections, decisions=decisions), rejections


@pytest.mark.parametrize("ruling,owner", [("ABSTAIN", ""), ("PERMANENT_OWNER", "MIM:0000001")])
def test_projection_keeps_original_wide_veto_and_no_external_identity(tmp_path, ruling, owner):
    decision, _ = inputs(tmp_path)
    decision["decision"] = ruling
    rows, rejections = build(tmp_path, decision)
    assert rows[0]["mim_record_id"] == owner and rows[0]["occurrence_count"] == 1
    assert rows[0]["mim_id"] == ""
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


@pytest.mark.parametrize("label,as_synonym", [
    ("Test   A", False),
    ("Test A", True),
], ids=["preferred", "raw-text"])
def test_reviewed_owner_respects_normalized_name_rejection(tmp_path, label, as_synonym):
    decision, _ = inputs(tmp_path, label=label)
    owner = tmp_path / decision["owner_record"]
    data = yaml.safe_load(owner.read_text())
    if as_synonym:
        data["preferred_term"] = "Different preferred name"
        data["synonyms"].append({"synonym_text": label, "synonym_type": "RAW_TEXT"})

    def index_owner():
        owner.write_text(yaml.safe_dump(data))
        decision["owner_sha256"] = hashlib.sha256(owner.read_bytes()).hexdigest()
        return builder.load_mim_index(tmp_path, native_contract_sha256=PIN)[0]

    key = builder._normalize(label)
    assert index_owner()[key]["mim_record_id"] == "MIM:0000001"
    rows, _ = build(tmp_path, decision)
    assert rows[0]["mim_record_id"] == "MIM:0000001"
    assert rows[0]["mim_id"] == ""

    # The rejection matches under ordinary normalization, even with extra spaces.
    data["synonyms"].append({"synonym_text": "TEST A", "synonym_type": "REJECTED_LABEL"})
    assert key not in index_owner()
    with pytest.raises(ValueError, match="one active catalog owner"):
        build(tmp_path, decision)
    decision["decision"] = "ABSTAIN"
    rows, _ = build(tmp_path, decision)
    assert rows[0]["mim_id"] == rows[0]["mim_record_id"] == ""


@pytest.mark.parametrize("catalog,source_label,rejected", [
    ("Maß", "MASS", "MASS"),
    ("Straße", "STRASSE", "STRASSE"),
    ("MASS", "Maß", "Maß"),
    ("Maß x 4 H2O", "MASS x 4 H2O", "MASS·4H2O"),
])
@pytest.mark.parametrize("as_synonym", [False, True], ids=["preferred", "raw-text"])
def test_folded_claim_cannot_override_rejected_source_label(
    tmp_path, monkeypatch, catalog, source_label, rejected, as_synonym,
):
    decision, source = inputs(tmp_path, label=source_label)
    medium = yaml.safe_load(source.read_text())
    component = medium["ingredients"][0]
    medium["solutions"] = [{"composition": [component.copy()]}]
    source.write_text(yaml.safe_dump(medium))
    decision["source_rows"] = 2
    decision["cohort_sha256"] = scope.cohort_digest([
        scope.source_digest("a.yaml", "CM:one", field, 0, component)
        for field in ("ingredients", "solutions/0/composition")
    ])

    owner = tmp_path / decision["owner_record"]
    data = yaml.safe_load(owner.read_text())
    data["preferred_term"] = "Different name" if as_synonym else catalog
    if as_synonym:
        data["synonyms"].append({"synonym_text": catalog, "synonym_type": "RAW_TEXT"})

    def save_owner():
        owner.write_text(yaml.safe_dump(data))
        decision["owner_sha256"] = hashlib.sha256(owner.read_bytes()).hexdigest()

    # A unique folded spelling is sufficient until this owner rejects the source.
    save_owner()
    rows, _ = build(tmp_path, decision)
    assert rows[0]["mim_record_id"] == "MIM:0000001"
    assert rows[0]["occurrence_count"] == 2
    data["synonyms"].append({"synonym_text": rejected, "synonym_type": "REJECTED_LABEL"})
    save_owner()
    (tmp_path / scope.PATH).write_text(json.dumps({"version": 1, "decisions": [decision]}))
    output = tmp_path / "comparison.tsv"
    monkeypatch.setenv("CULTUREMECH_ROOT", str(tmp_path))
    monkeypatch.setenv("MEDIAINGREDIENTMECH_ROOT", str(tmp_path))
    monkeypatch.setattr(sys, "argv", [
        "builder", "--mim", str(tmp_path), "--culturemech", str(tmp_path),
        "--mim-stable-id-contract-sha256", PIN, "--output", str(output), "--format", "both",
    ])
    with pytest.raises(ValueError, match="one active catalog owner"):
        builder.main()
    assert not output.exists()
    assert not output.with_suffix(".yaml").exists()

    decision["decision"] = "ABSTAIN"
    rows, _ = build(tmp_path, decision)
    assert rows[0]["mapping_status"] == "SOURCE_ABSTAIN"
    assert rows[0]["mim_id"] == rows[0]["mim_record_id"] == ""


def test_unresolved_raw_claimant_permits_only_abstention(tmp_path):
    decision, _ = inputs(tmp_path, other={
        "mim_id": "MIM:0000002", "identifier": "UNMAPPED_123", "mapping_status": "UNMAPPED",
        "preferred_term": "Other spelling",
        "synonyms": [{"synonym_text": "Reviewed form", "synonym_type": "RAW_TEXT"}],
    })
    with pytest.raises(ValueError, match="one active catalog owner"):
        build(tmp_path, decision)
    decision["decision"] = "ABSTAIN"
    rows, _ = build(tmp_path, decision)
    assert rows[0]["mim_id"] == rows[0]["mim_record_id"] == ""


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
        scope.load_decisions(tmp_path, builder.load_mim_index(tmp_path, native_contract_sha256=PIN)[0])


@pytest.mark.parametrize("ruling,status,reference,matches", [
    ("PERMANENT_OWNER", "MIM_OWNER_ONLY", "MIM:0000001", 1),
    ("ABSTAIN", "SOURCE_ABSTAIN", "", 0),
])
def test_reviewed_decision_tsv(tmp_path, monkeypatch, capsys, ruling, status, reference, matches):
    decision, _ = inputs(tmp_path)
    decision["decision"] = ruling
    (tmp_path / scope.PATH).write_text(json.dumps({"version": 1, "decisions": [decision]}))
    output = tmp_path / "comparison.tsv"
    # Only bypass repository discovery. Run the native contract, scan, join and writer.
    monkeypatch.setattr(builder, "require_mech_roots", lambda *args, **kwargs: None)
    monkeypatch.setattr(sys, "argv", [
        "builder", "--mim", str(tmp_path), "--culturemech", str(tmp_path),
        "--mim-stable-id-contract-sha256", PIN, "--output", str(output), "--format", "tsv",
    ])
    builder.main()
    with output.open(newline="") as stream:
        row, = csv.DictReader(stream, delimiter="\t")
    assert row == {
        "ingredient_name": "Reviewed form", "occurrence_count": "1", "example_media": "CM:one",
        "mapping_status": status, "mim_id": "", "mim_record_id": reference,
        "chebi_id": "", "culturemech_term_id": "", "cas_rn": "",
        "kg_microbe_node_id": "", "synonyms": "",
    }
    report = " ".join(capsys.readouterr().out.split())
    assert f"Resolved: {matches} matched to MIM, {1 - matches} not in MIM" in report
    assert f"Matched to MIM record: {matches} ({100 * matches}%)" in report


def test_reviewed_decision_refuses_incomplete_native_inventory(tmp_path):
    decision, _ = inputs(tmp_path, other={"mim_id": "MIM:0000002", "identifier": "UNMAPPED_2"})
    with pytest.raises(ValueError, match="unreadable native records"):
        build(tmp_path, decision)
