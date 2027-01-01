"""Synthetic role-qualification contrasts;2026-12-01;issues220/228/267."""
import hashlib
import json
from copy import deepcopy
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator

from kg_microbe_governance.artifacts.scripts import authority_role_witness_qualification as contract
from kg_microbe_governance.artifacts.scripts import authority_witness_qualification as base


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True) + "\n").encode()


def cell(purpose="definition", dimension="definition", disposition="QUALIFIED_EXACT"):
    return {"coverage_id": purpose + "-" + dimension, "purpose": purpose, "original_field": "relation",
            "original_id": "RO:0000001", "semantic_role": "predicate",
            "axis": "claim" if purpose == "source_report" else "relation", "dimension": dimension,
            "scope": {"CONTEXT_ONLY": "context", "PARTIAL": "partial", "QUALIFIED_EXACT": "exact"}[disposition],
            "assertion_scope": "Original synthetic assertion only.", "disposition": disposition,
            "review_receipt_sha256": sha("semantic-review") if disposition == "QUALIFIED_EXACT" else None}


@pytest.fixture
def records():
    iri = "https://example.invalid/RO_0000001"
    binding = {
        "packet_binding": {"occurrence_id": "urn:synthetic:role-occurrence",
            "original_fields": {"subject": "EX:subject", "predicate": "biolink:synthetic",
                                "relation": "RO:0000001", "object": "EX:object"},
            "source_instances": [
                {"role": "packet", "locator": "packet.json", "sha256": sha("packet")},
                {"role": "packet_input", "locator": "occurrence:input.json", "sha256": sha("input")},
                {"role": "packet_input", "locator": "source:input.json", "sha256": sha("input")},
                {"role": "embedded_source_text", "locator": "source_records[0].text", "sha256": sha("body")}]},
        "original_field": "relation", "entity": "RO:0000001",
        "source": {"identity": "synthetic-role-ontology", "reference": "https://example.invalid/ro.owl",
                   "sha256": sha("synthetic-rdf"), "format": "rdfxml_role_definition_context",
                   "version": {"kind": "embedded", "value": "https://example.invalid/release/1"},
                   "version_role": "inspected_retained_release", "original_generating_version": "NOT_ESTABLISHED"},
        "role_definition": {"source_entity": iri, "ontology_iri": "https://example.invalid/ro.owl",
            "definition_locator": {"property_iri": iri, "field_iri": "http://purl.obolibrary.org/obo/IAO_0000115"},
            "extent": "full_selected_property_and_direct_named_parent_domain_range_nodes_and_selected_axioms",
            "bridge": {"identity": "synthetic-namespace-witness", "reference": "https://example.invalid/bridge",
                "sha256": sha("synthetic-bridge"), "version": "content-sha256:" + sha("synthetic-bridge"),
                "namespace": "RO", "original_id": "RO:0000001", "source_entity": iri,
                "entry_locator": {"entry_original_id": "RO:0000001"}, "replay_sha256": sha("bridge-replay")}},
        "replay": {"implementation_sha256": sha("implementation"), "facts_sha256": sha("facts"),
                   "definition_sha256": sha("definition"), "context_sha256": sha("context")},
        "explanation": {"author_id": "synthetic-author", "authorship": "independently_authored_declared",
                        "text_sha256": sha("independent explanation")}}
    review = {"status": "INDEPENDENTLY_REVIEWED", "basis": "Synthetic independently pinned receipt.",
              "review_receipt_sha256": sha("origin-review")}
    registration = {"profile": contract.PROFILE, "registration_id": "synthetic-role-registration",
                    "status": "SCOPED_REVIEW_RECORD_NOT_NATIVE_ADMISSION", "binding": deepcopy(binding),
                    "coverage": [cell()], **{name: deepcopy(review) for name in contract.REVIEW_FIELDS}}
    policy = {"profile": contract.POLICY_PROFILE, "policy_id": "synthetic-role-policy",
              "scope": "QUALIFICATION_CONTRACT_ONLY_NOT_NATIVE_ADMISSION", "protocol_id": "synthetic-future-role-profile",
              "registrations": [], "review_receipt_sha256s": [sha("origin-review"), sha("semantic-review")],
              "replay_implementation_sha256s": [sha("implementation")]}
    return binding, registration, policy


def arguments(records, synchronize=True):
    binding, registration, policy = deepcopy(records)
    if synchronize:
        registration["binding"] = deepcopy(binding)
    raw = encoded(registration)
    policy["registrations"] = [{"registration_id": registration["registration_id"],
                               "sha256": hashlib.sha256(raw).hexdigest()}]
    policy_raw = encoded(policy)
    return dict(registration_raw=raw, policy_raw=policy_raw,
                expected_registration_sha256=hashlib.sha256(raw).hexdigest(),
                expected_policy_sha256=hashlib.sha256(policy_raw).hexdigest(), binding=binding)


def check(records, **kwargs):
    return contract.validate_role_authority_qualification(**arguments(records, **kwargs))


def test_valid_role_binding_preserves_original_and_no_admission(records):
    Draft202012Validator.check_schema(contract.SCHEMA)
    result = check(records)
    assert result["entity"] == "RO:0000001"
    assert result["source_entity"] == "https://example.invalid/RO_0000001"
    assert result["original_fields"]["predicate"] == "biolink:synthetic"
    assert result["eligible_coverage"] == records[1]["coverage"]
    assert result["native_profile_admitted"] is result["scientific_approval"] is False
    assert result["complete_source_report"] is False
    assert result["original_generating_version"] == "NOT_ESTABLISHED"
    assert result["verified_quotes"] == result["calibration_credit"] == result["production_credit"] == 0
    assert "NOT_GENERATING_RELEASE" in result["bridge_version_role"]


@pytest.mark.parametrize("dimension", ["definition", "direction", "domain_range", "specificity", "qualifiers"])
def test_each_model_dimension_is_separate(records, dimension):
    records[1]["coverage"] = [cell("modeling", dimension)]
    assert [x["dimension"] for x in check(records)["eligible_coverage"]] == [dimension]


@pytest.mark.parametrize("review", list(contract.REVIEW_FIELDS))
def test_exact_coverage_requires_each_independent_review(records, review):
    records[1][review].update(status="UNESTABLISHED", review_receipt_sha256=None)
    with pytest.raises(contract.QualificationError, match="requires independent origin"):
        check(records)


@pytest.mark.parametrize("disposition", ["CONTEXT_ONLY", "PARTIAL"])
def test_context_and_partial_do_not_create_qualified_definition(records, disposition):
    for key in contract.REVIEW_FIELDS:
        records[1][key].update(status="UNESTABLISHED", review_receipt_sha256=None)
    records[1]["coverage"] = [cell(disposition=disposition)]
    result = check(records)
    assert not result["eligible_coverage"]
    assert result["context_coverage"] == records[1]["coverage"]


@pytest.mark.parametrize("source", ["definition", "bridge"])
@pytest.mark.parametrize("index", [0, 1, 2, 3])
def test_original_source_copy_refuses_for_both_authorities(records, source, index):
    binding = records[0]
    target = binding["source"] if source == "definition" else binding["role_definition"]["bridge"]
    target["sha256"] = binding["packet_binding"]["source_instances"][index]["sha256"]
    with pytest.raises(contract.QualificationError, match="source-instance copy"):
        check(records)


@pytest.mark.parametrize("damage", ["original_id", "entry_id", "source_entity", "definition_entity", "namespace", "same_source"])
def test_bridge_and_definition_bind_exact_distinct_roles(records, damage):
    binding = records[0]
    role = binding["role_definition"]
    if damage == "entry_id":
        role["bridge"]["entry_locator"]["entry_original_id"] = "RO:0000002"
    elif damage == "definition_entity":
        role["definition_locator"]["property_iri"] = "https://example.invalid/other"
    elif damage == "same_source":
        role["bridge"]["sha256"] = binding["source"]["sha256"]
    else:
        role["bridge"][damage] = {"original_id": "RO:0000002", "source_entity": "https://example.invalid/other", "namespace": "EX"}[damage]
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("damage", ["predicate", "object", "relation_iri", "missing_body", "duplicate_locator"])
def test_original_field_and_closure_not_substitutable(records, damage):
    binding = records[0]
    if damage in {"predicate", "object"}:
        binding["original_field"] = damage
    elif damage == "relation_iri":
        binding["entity"] = binding["role_definition"]["source_entity"]
    elif damage == "missing_body":
        binding["packet_binding"]["source_instances"][-1]["role"] = "packet_input"
    else:
        binding["packet_binding"]["source_instances"][2] = deepcopy(binding["packet_binding"]["source_instances"][1])
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("damage", ["identity", "endpoint", "literature", "source_report_direction", "wrong_role", "missing_definition", "parent_only", "paper_format", "snapshot", "version_role", "generating"])
def test_unsupported_capability_or_representation_refuses(records, damage):
    binding, registration, _ = records
    if damage == "identity":
        registration["coverage"] = [cell("identity", "identity")]
    elif damage == "endpoint":
        registration["coverage"][0]["axis"] = "subject_node"
    elif damage == "literature":
        registration["coverage"][0]["axis"] = "literature"
    elif damage == "source_report_direction":
        registration["coverage"] = [cell("source_report", "direction")]
    elif damage == "wrong_role":
        registration["coverage"][0]["semantic_role"] = "object"
    elif damage == "missing_definition":
        binding["replay"]["definition_sha256"] = None
    elif damage == "parent_only":
        binding["role_definition"]["extent"] = "named_parent_only"
    elif damage == "paper_format":
        binding["source"]["format"] = "jats"
    elif damage == "snapshot":
        binding["source"]["version"]["kind"] = "content_snapshot"
    elif damage == "version_role":
        binding["source"]["version_role"] = "inspected_content_snapshot"
    else:
        binding["source"]["original_generating_version"] = "ESTABLISHED"
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("field", ["context", "bridge_replay", "bridge_version", "bridge_sha", "explanation", "release", "ontology", "original_predicate"])
def test_actual_replay_drift_is_not_restamped(records, field):
    binding = records[0]
    if field == "context":
        binding["replay"]["context_sha256"] = sha("changed context")
    elif field == "bridge_replay":
        binding["role_definition"]["bridge"]["replay_sha256"] = sha("changed bridge")
    elif field == "bridge_version":
        binding["role_definition"]["bridge"]["version"] = "content-sha256:" + sha("different bytes")
    elif field == "bridge_sha":
        binding["role_definition"]["bridge"]["sha256"] = sha("different bridge")
    elif field == "explanation":
        binding["explanation"]["text_sha256"] = sha("changed text")
    elif field == "release":
        binding["source"]["version"]["value"] = "https://example.invalid/release/2"
    elif field == "ontology":
        binding["role_definition"]["ontology_iri"] = "https://example.invalid/other-ontology"
    else:
        binding["packet_binding"]["original_fields"]["predicate"] = "biolink:different"
    with pytest.raises(contract.QualificationError, match="Caller-derived role binding differs"):
        check(records, synchronize=False)


def test_source_report_requires_matching_definition_and_scope(records):
    records[1]["coverage"] = [cell("source_report")]
    with pytest.raises(contract.QualificationError, match="corresponding qualified definition"):
        check(records)
    records[1]["coverage"].append(cell())
    assert len(check(records)["eligible_coverage"]) == 2
    records[1]["coverage"][-1]["assertion_scope"] = "Different synthetic assertion."
    with pytest.raises(contract.QualificationError, match="corresponding qualified definition"):
        check(records)


def test_bridge_snapshot_is_not_an_ontology_or_generating_release(records):
    binding = records[0]
    assert binding["role_definition"]["bridge"]["version"].startswith("content-sha256:")
    assert binding["source"]["version"]["value"].startswith("https://example.invalid/release/")
    result = check(records)
    assert result["original_generating_version"] == "NOT_ESTABLISHED"
    assert result["bridge_version_role"] == "INSPECTED_BRIDGE_REPRESENTATION_ONLY_NOT_GENERATING_RELEASE"


def test_independently_expected_policy_is_required(records):
    args = arguments(records)
    args["expected_policy_sha256"] = sha("different policy")
    with pytest.raises(contract.QualificationError, match="trust anchor"):
        contract.validate_role_authority_qualification(**args)
    args = arguments(records)
    args["expected_registration_sha256"] = sha("different registration")
    with pytest.raises(contract.QualificationError, match="trust anchor"):
        contract.validate_role_authority_qualification(**args)


@pytest.mark.parametrize("member", ["review_receipt_sha256s", "replay_implementation_sha256s"])
def test_policy_controls_actual_review_and_implementation(records, member):
    records[2][member] = [sha("different")]
    with pytest.raises(contract.QualificationError, match="outside"):
        check(records)


def test_policy_api_and_duplicate_policy_registration(records):
    args = arguments(records)
    policy = contract.validate_role_policy(args["policy_raw"], args["expected_policy_sha256"])
    policy["registrations"].append(deepcopy(policy["registrations"][0]))
    raw = encoded(policy)
    with pytest.raises(contract.QualificationError, match="Duplicate role registration"):
        contract.validate_role_policy(raw, hashlib.sha256(raw).hexdigest())


def test_duplicate_keys_and_unknown_fields_refuse(records):
    args = arguments(records)
    raw = args["policy_raw"].replace(b'{', b'{"profile":"duplicate",', 1)
    with pytest.raises(contract.QualificationError, match="Duplicate JSON key"):
        contract.validate_role_policy(raw, hashlib.sha256(raw).hexdigest())
    records[0]["role_definition"]["implicit_prefix_expansion"] = True
    with pytest.raises(contract.QualificationError, match="Invalid closed"):
        check(records)


def test_old_contract_is_unchanged_and_does_not_admit_role_record(records):
    for name in ("hash", "text", "original_fields", "source_instance", "packet_binding", "review", "explanation"):
        assert contract.SCHEMA["$defs"][name] == base.SCHEMA["$defs"][name]
    args = arguments(records)
    with pytest.raises(base.QualificationError):
        base.validate_authority_qualification(**args)
    resource = files("kg_microbe_governance").joinpath("artifacts/schema/authority_witness_qualification.yaml")
    assert hashlib.sha256(resource.read_bytes()).hexdigest() == "e7280cf44f1812264b2e4715bdde417e3761c4dbb502ead21ccd4ffcb07da6fb"
    role_resource = files("kg_microbe_governance").joinpath("artifacts/schema/authority_role_witness_qualification.yaml")
    assert json.loads(role_resource.read_bytes()) == contract.SCHEMA
