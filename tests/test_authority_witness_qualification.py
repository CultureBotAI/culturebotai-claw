"""Synthetic closed qualification controls; issues220/228/267, 2026-11-30."""
import hashlib
import json
import tomllib
from copy import deepcopy
from fnmatch import fnmatch
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from kg_microbe_governance.artifacts.scripts import authority_witness_qualification as contract


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True) + "\n").encode()


def coverage(field, purpose="identity", dimension=None, disposition="QUALIFIED_EXACT"):
    role = contract.FIELD_ROLES[field]
    return {
        "coverage_id": purpose + "-" + field, "purpose": purpose, "original_field": field,
        "original_id": {"subject": "EX:subject", "predicate": "EX:predicate",
                        "relation": "EX:relation", "object": "EX:object"}[field],
        "semantic_role": role,
        "axis": "claim" if purpose == "source_report" else contract.ROLE_AXES[role],
        "dimension": dimension or purpose, "assertion_scope": "The original synthetic assertion.",
        "scope": {"CONTEXT_ONLY": "context", "PARTIAL": "partial", "QUALIFIED_EXACT": "exact"}[
            disposition],
        "disposition": disposition,
        "review_receipt_sha256": sha("semantic-review") if disposition == "QUALIFIED_EXACT" else None,
    }


@pytest.fixture
def records():
    binding = {
        "packet_binding": {
            "occurrence_id": "urn:synthetic:occurrence",
            "original_fields": {"subject": "EX:subject", "predicate": "EX:predicate",
                                "relation": "EX:relation", "object": "EX:object"},
            "source_instances": [
                {"role": "packet", "locator": "packet.json", "sha256": sha("packet")},
                {"role": "packet_input", "locator": "occurrence:inputs.json", "sha256": sha("input")},
                {"role": "packet_input", "locator": "source:inputs.json", "sha256": sha("input")},
                {"role": "embedded_source_text", "locator": "source_records[0].text",
                 "sha256": sha("body")},
            ],
        },
        "original_field": "subject", "entity": "EX:subject",
        "source": {"identity": "synthetic-authority", "reference": "https://example.invalid/source",
                   "sha256": sha("authority"), "format": "obo_term_links",
                   "version": {"kind": "embedded", "value": "synthetic-v1"},
                   "version_role": "inspected_retained_release",
                   "original_generating_version": "NOT_ESTABLISHED"},
        "replay": {"implementation_sha256": sha("implementation"), "facts_sha256": sha("facts"),
                   "definition_sha256": sha("definition"), "context_sha256": sha("context")},
        "explanation": {"author_id": "synthetic-author",
                        "authorship": "independently_authored_declared",
                        "text_sha256": sha("independent explanation")},
    }
    review = {"status": "INDEPENDENTLY_REVIEWED", "basis": "Synthetic independently pinned review.",
              "review_receipt_sha256": sha("origin-review")}
    registration = {
        "profile": contract.PROFILE, "registration_id": "synthetic-registration",
        "status": "SCOPED_REVIEW_RECORD_NOT_NATIVE_ADMISSION", "binding": deepcopy(binding),
        "source_origin": deepcopy(review), "independence": deepcopy(review),
        "explanation_authorship": deepcopy(review), "coverage": [coverage("subject")],
    }
    policy = {
        "profile": contract.POLICY_PROFILE, "policy_id": "synthetic-policy",
        "scope": "QUALIFICATION_CONTRACT_ONLY_NOT_NATIVE_ADMISSION",
        "protocol_id": "synthetic-future-profile", "registrations": [],
        "review_receipt_sha256s": [sha("origin-review"), sha("semantic-review")],
        "replay_implementation_sha256s": [sha("implementation")],
    }
    return binding, registration, policy


def arguments(records, *, synchronize=True):
    binding, registration, policy = deepcopy(records)
    if synchronize:
        registration["binding"] = deepcopy(binding)
    reg_raw = encoded(registration)
    policy["registrations"] = [{"registration_id": registration["registration_id"],
                               "sha256": hashlib.sha256(reg_raw).hexdigest()}]
    policy_raw = encoded(policy)
    return dict(registration_raw=reg_raw, policy_raw=policy_raw,
                expected_registration_sha256=hashlib.sha256(reg_raw).hexdigest(),
                expected_policy_sha256=hashlib.sha256(policy_raw).hexdigest(), binding=binding)


def check(records, **kwargs):
    return contract.validate_authority_qualification(**arguments(records, **kwargs))


def test_schema_is_valid_and_records_are_not_native_admission(records):
    Draft202012Validator.check_schema(contract.SCHEMA)
    result = check(records)
    assert result["native_profile_admitted"] is False
    assert result["scientific_approval"] is False
    assert result["complete_source_report"] is False
    assert result["original_generating_version"] == "NOT_ESTABLISHED"
    assert result["verified_quotes"] == result["calibration_credit"] == result["production_credit"] == 0
    assert result["eligible_coverage"] == records[1]["coverage"]


@pytest.mark.parametrize("field", ["subject", "object", "predicate", "relation"])
def test_valid_exact_role(records, field):
    binding, registration, _ = records
    binding["original_field"] = field
    binding["entity"] = binding["packet_binding"]["original_fields"][field]
    purpose = "definition" if field in {"predicate", "relation"} else "identity"
    registration["coverage"] = [coverage(field, purpose)]
    result = check(records)
    assert result["original_field"] == field
    assert result["eligible_coverage"][0]["original_id"] == binding["entity"]
    assert result["original_fields"]["predicate"] != result["original_fields"]["relation"]


@pytest.mark.parametrize("review_name", ["source_origin", "independence", "explanation_authorship"])
def test_qualified_requires_independent_reviews(records, review_name):
    records[1][review_name].update(status="UNESTABLISHED", review_receipt_sha256=None)
    with pytest.raises(contract.QualificationError, match="requires independent origin"):
        check(records)


@pytest.mark.parametrize("disposition", ["CONTEXT_ONLY", "PARTIAL"])
def test_context_or_partial_never_qualifies_resolved_roles(records, disposition):
    for key in ("source_origin", "independence", "explanation_authorship"):
        records[1][key].update(status="UNESTABLISHED", review_receipt_sha256=None)
    records[1]["coverage"] = [coverage("subject", disposition=disposition)]
    result = check(records)
    assert result["eligible_coverage"] == []
    assert len(result["context_coverage"]) == 1
    assert result["complete_source_report"] is False


@pytest.mark.parametrize("index", [0, 1, 2, 3])
def test_packet_input_and_embedded_body_copies_refuse(records, index):
    records[0]["source"]["sha256"] = records[0]["packet_binding"]["source_instances"][index]["sha256"]
    with pytest.raises(contract.QualificationError, match="source-instance copy"):
        check(records)


def test_duplicate_content_with_distinct_input_roles_is_preserved(records):
    result = check(records)
    assert result["eligible_coverage"]
    assert records[0]["packet_binding"]["source_instances"][1]["sha256"] == (
        records[0]["packet_binding"]["source_instances"][2]["sha256"])


@pytest.mark.parametrize("damage", ["duplicate_locator", "no_packet", "no_body"])
def test_closure_shape_refuses(records, damage):
    instances = records[0]["packet_binding"]["source_instances"]
    if damage == "duplicate_locator":
        instances[2] = deepcopy(instances[1])
    elif damage == "no_packet":
        instances[0]["role"] = "packet_input"
    else:
        instances[-1]["role"] = "packet_input"
    with pytest.raises(contract.QualificationError, match="source-instance|closure"):
        check(records)


@pytest.mark.parametrize("damage", ["entity", "field_role", "predicate_relation", "axis", "dimension"])
def test_role_binding_has_no_alias_or_swap(records, damage):
    binding, registration, _ = records
    item = registration["coverage"][0]
    if damage == "entity":
        binding["entity"] = "EX:another"
    elif damage == "field_role":
        item["semantic_role"] = "predicate"
    elif damage == "predicate_relation":
        binding["original_field"] = "predicate"
        binding["entity"] = "EX:relation"
    elif damage == "axis":
        item["axis"] = "object_node"
    else:
        item["dimension"] = "definition"
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("field", ["unknown", None, True, []])
def test_unsupported_selected_field_refuses(records, field):
    records[0]["original_field"] = field
    with pytest.raises(contract.QualificationError, match="Invalid closed"):
        check(records)


@pytest.mark.parametrize("member", ["source", "replay", "explanation", "packet_binding"])
def test_caller_registration_drift_refuses(records, member):
    binding, registration, _ = records
    if member == "source":
        binding[member]["version"]["value"] = "different-version"
    elif member == "replay":
        binding[member]["context_sha256"] = sha("different-context")
    elif member == "explanation":
        binding[member]["text_sha256"] = sha("changed explanation")
    else:
        binding[member]["original_fields"]["relation"] = "EX:another-relation"
    assert binding != registration["binding"]
    with pytest.raises(contract.QualificationError, match="Caller-derived binding differs"):
        check(records, synchronize=False)


@pytest.mark.parametrize("damage", ["role", "snapshot", "generating"])
def test_version_roles_never_infer_generation(records, damage):
    source = records[0]["source"]
    if damage == "role":
        source["version_role"] = "inspected_content_snapshot"
    elif damage == "snapshot":
        source["version"] = {"kind": "content_snapshot", "value": sha("different-source")}
        source["version_role"] = "inspected_content_snapshot"
    else:
        source["original_generating_version"] = "ESTABLISHED"
    with pytest.raises(contract.QualificationError):
        check(records)


def test_content_snapshot_binds_actual_source_digest(records):
    source = records[0]["source"]
    source["version"] = {"kind": "content_snapshot", "value": source["sha256"]}
    source["version_role"] = "inspected_content_snapshot"
    assert check(records)["original_generating_version"] == "NOT_ESTABLISHED"


@pytest.mark.parametrize("purpose", ["definition", "modeling", "source_report"])
def test_identity_or_parent_facts_do_not_supply_definition(records, purpose):
    records[0]["replay"]["definition_sha256"] = None
    records[1]["coverage"] = [coverage("subject", purpose, dimension="definition")]
    with pytest.raises(contract.QualificationError, match="Definition coverage lacks"):
        check(records)


@pytest.mark.parametrize("fmt", ["rdfxml_named_axioms", "ncbi_taxonomy_xml"])
def test_unimplemented_definition_formats_refuse(records, fmt):
    records[0]["source"]["format"] = fmt
    with pytest.raises(contract.QualificationError, match="Unsupported definition"):
        check(records)


@pytest.mark.parametrize("fmt", ["jats", "europepmc_abstract", "html", "authority_text"])
def test_papers_and_unsupported_source_relabels_refuse(records, fmt):
    records[0]["source"]["format"] = fmt
    with pytest.raises(contract.QualificationError, match="Invalid closed"):
        check(records)


def test_report_role_needs_its_exact_underlying_qualification(records):
    records[1]["coverage"] = [coverage("subject", "source_report", dimension="identity")]
    with pytest.raises(contract.QualificationError, match="corresponding qualified"):
        check(records)


def test_report_role_is_not_complete_source_report(records):
    records[1]["coverage"].append(coverage("subject", "source_report", dimension="identity"))
    result = check(records)
    assert len(result["eligible_coverage"]) == 2
    assert result["complete_source_report"] is False


def test_report_role_cannot_borrow_another_scope(records):
    records[1]["coverage"].append(coverage("subject", "source_report", dimension="identity"))
    records[1]["coverage"][1]["assertion_scope"] = "Another assertion."
    with pytest.raises(contract.QualificationError, match="corresponding qualified"):
        check(records)


@pytest.mark.parametrize("damage", ["semantic_review", "origin_review", "implementation"])
def test_qualification_requires_external_policy_pins(records, damage):
    if damage == "semantic_review":
        records[1]["coverage"][0]["review_receipt_sha256"] = sha("unrecognized-semantic-review")
    elif damage == "origin_review":
        records[1]["source_origin"]["review_receipt_sha256"] = sha("unrecognized-origin-review")
    else:
        records[0]["replay"]["implementation_sha256"] = sha("different-parser")
    with pytest.raises(contract.QualificationError, match="policy|semantic review"):
        check(records)


@pytest.mark.parametrize("which", ["registration", "policy"])
def test_expected_trust_anchor_cannot_be_taken_from_record(records, which):
    args = arguments(records)
    args["expected_" + which + "_sha256"] = sha("wrong-external-pin")
    with pytest.raises(contract.QualificationError, match="expected trust anchor"):
        contract.validate_authority_qualification(**args)


def test_policy_must_recognize_exact_registration(records):
    args = arguments(records)
    policy = json.loads(args["policy_raw"])
    policy["registrations"][0]["sha256"] = sha("different-registration")
    args["policy_raw"] = encoded(policy)
    args["expected_policy_sha256"] = hashlib.sha256(args["policy_raw"]).hexdigest()
    with pytest.raises(contract.QualificationError, match="Registration is outside"):
        contract.validate_authority_qualification(**args)


@pytest.mark.parametrize("which", ["registration", "policy"])
def test_duplicate_json_keys_are_not_overwritten(records, which):
    args = arguments(records)
    key = which + "_raw"
    raw = args[key]
    args[key] = b'{"profile":"hidden",' + raw[1:]
    args["expected_" + which + "_sha256"] = hashlib.sha256(args[key]).hexdigest()
    with pytest.raises(contract.QualificationError, match="Duplicate JSON key"):
        contract.validate_authority_qualification(**args)


def test_nonfinite_and_unexpected_fields_refuse(records):
    args = arguments(records)
    args["registration_raw"] = args["registration_raw"][:-2] + b', "extra": NaN}\n'
    args["expected_registration_sha256"] = hashlib.sha256(args["registration_raw"]).hexdigest()
    with pytest.raises(contract.QualificationError, match="Nonfinite"):
        contract.validate_authority_qualification(**args)
    records[1]["native_approved"] = True
    with pytest.raises(contract.QualificationError, match="Invalid closed"):
        check(records)


@pytest.mark.parametrize("damage", ["scope", "duplicate_coverage", "predicate_identity"])
def test_no_coverage_promotion_by_status_or_duplicate(records, damage):
    if damage == "scope":
        records[1]["coverage"][0]["scope"] = "context"
    elif damage == "duplicate_coverage":
        records[1]["coverage"] *= 2
    else:
        records[0]["original_field"] = "predicate"
        records[0]["entity"] = "EX:predicate"
        records[1]["coverage"] = [coverage("predicate")]
    with pytest.raises(contract.QualificationError):
        check(records)


def test_returned_eligibility_does_not_mutate_inputs(records):
    original = deepcopy(records)
    result = check(records)
    result["eligible_coverage"][0]["original_id"] = "changed"
    assert records == original


def test_schema_resource_and_existing_full_distribution_patterns_agree():
    root = Path(__file__).resolve().parents[1]
    schema = root / "src/kg_microbe_governance/artifacts/schema/authority_witness_qualification.yaml"
    assert json.loads(schema.read_text()) == contract.SCHEMA
    assert contract.SCHEMA["$defs"]["registration"]["properties"]["profile"]["const"] == contract.PROFILE
    assert contract.SCHEMA["$defs"]["policy"]["properties"]["profile"]["const"] == contract.POLICY_PROFILE
    config = tomllib.loads((root / "pyproject.toml").read_text())
    patterns = config["tool"]["setuptools"]["package-data"]["kg_microbe_governance"]
    for resource in ("artifacts/schema/authority_witness_qualification.yaml",
                     "artifacts/scripts/authority_witness_qualification.py"):
        assert any(fnmatch(resource, pattern) for pattern in patterns)


@pytest.mark.parametrize("damage", ["newline", "short", "boolean"])
def test_digest_fields_are_exact_hashes(records, damage):
    records[0]["replay"]["context_sha256"] = {
        "newline": sha("context") + "\n", "short": "a" * 63, "boolean": True,
    }[damage]
    with pytest.raises(contract.QualificationError, match="Invalid closed"):
        check(records)
