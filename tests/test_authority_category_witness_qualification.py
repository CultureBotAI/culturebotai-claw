"""Synthetic category/endpoint boundary controls; 2026-12-01; issues220/228/267."""
import hashlib
import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from kg_microbe_governance.artifacts.scripts import (
    authority_category_witness_qualification as contract,
)
from kg_microbe_governance.artifacts.scripts import authority_witness_qualification as base


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True) + "\n").encode()


def digest(value):
    return base._digest(base._canonical(value))


def review():
    return {"status": "INDEPENDENTLY_REVIEWED", "basis": "Synthetic independently recognized review.",
            "review_receipt_sha256": sha("review")}


def cell(purpose="modeling", dimension="category_fit"):
    result = {"coverage_id": purpose + "-" + dimension, "purpose": purpose, "original_field": "object",
              "original_id": "EX:object", "semantic_role": "object", "axis": "object_node",
              "dimension": dimension, "scope": "exact", "assertion_scope": "The whole original synthetic assertion.",
              "disposition": "QUALIFIED_EXACT", "review_receipt_sha256": sha("semantic")}
    if dimension == "category_fit":
        result["support"] = "supports"
    return result


def anchor_endpoint(records):
    _, registration, _, endpoint, qualification = records
    qualification["binding_sha256"] = digest(endpoint)
    registration["endpoint"] = {"binding_sha256": digest(endpoint), "qualification_sha256": digest(qualification)}


def comparison(records, item=None):
    binding, registration, _, endpoint, _ = records
    item = item or registration["coverage"][0]
    return {"coverage_id": item["coverage_id"], "status": "INDEPENDENTLY_REVIEWED",
            "review_receipt_sha256": sha("semantic"), "basis": "Synthetic comparison of both full contexts.",
            "category_binding_sha256": digest(binding),
            "endpoint_binding_sha256": registration["endpoint"]["binding_sha256"],
            "endpoint_qualification_sha256": registration["endpoint"]["qualification_sha256"],
            "category_context_sha256": binding["replay"]["context_sha256"],
            "endpoint_context_sha256": endpoint["replay"]["context_sha256"],
            "category_version": deepcopy(binding["source"]["version"]),
            "endpoint_version": deepcopy(endpoint["source"]["version"]),
            "assertion_scope": item["assertion_scope"], "support": item["support"],
            "interpretation": "Synthetic endpoint definition is compatible with this category context.",
            "limitations": "No biological edge truth, historical generating version or native admission."}


@pytest.fixture
def records():
    packet = {"occurrence_id": "urn:synthetic:category-occurrence",
              "original_fields": {"subject": "EX:subject", "predicate": "biolink:synthetic",
                                  "relation": "RO:0000001", "object": "EX:object"},
              "source_instances": [
                  {"role": "packet", "locator": "packet.json", "sha256": sha("packet")},
                  {"role": "packet_input", "locator": "occurrence:input.json", "sha256": sha("input")},
                  {"role": "packet_input", "locator": "source:input.json", "sha256": sha("input")},
                  {"role": "embedded_source_text", "locator": "source_records[0].text", "sha256": sha("body")}]}
    source = {"identity": "synthetic-ontology", "reference": "https://example.invalid/ontology",
              "sha256": sha("ontology"), "format": "obo_term_links", "version": {"kind": "embedded", "value": "1"},
              "version_role": "inspected_retained_release", "original_generating_version": "NOT_ESTABLISHED"}
    explanation = {"author_id": "synthetic-author", "authorship": "independently_authored_declared",
                   "text_sha256": sha("explanation")}
    endpoint = {"packet_binding": deepcopy(packet), "original_field": "object", "entity": "EX:object",
                "source": deepcopy(source), "explanation": deepcopy(explanation),
                "replay": {"implementation_sha256": sha("endpoint-implementation"), "facts_sha256": sha("facts"),
                           "definition_sha256": sha("definition"), "context_sha256": sha("endpoint-context")}}
    er = {"profile": base.PROFILE, "registration_id": "synthetic-endpoint-registration",
          "status": "SCOPED_REVIEW_RECORD_NOT_NATIVE_ADMISSION", "binding": endpoint,
          "coverage": [cell("identity", "identity"), cell("definition", "definition")],
          **{key: review() for key in ("source_origin", "independence", "explanation_authorship")}}
    ep = {"profile": base.POLICY_PROFILE, "policy_id": "synthetic-endpoint-policy",
          "scope": "QUALIFICATION_CONTRACT_ONLY_NOT_NATIVE_ADMISSION", "protocol_id": "synthetic-profile",
          "registrations": [{"registration_id": er["registration_id"], "sha256": base._digest(encoded(er))}],
          "review_receipt_sha256s": [sha("review"), sha("semantic")],
          "replay_implementation_sha256s": [sha("endpoint-implementation")]}
    qualification = base.validate_authority_qualification(
        encoded(er), encoded(ep), expected_registration_sha256=base._digest(encoded(er)),
        expected_policy_sha256=base._digest(encoded(ep)), binding=endpoint)
    source.update(identity="synthetic-category-model", sha256=sha("category-model"),
                  format="biolink_prefix_category_definition")
    binding = {"packet_binding": packet, "original_field": "object", "entity": "EX:object", "source": source,
               "category_reference": {"packet_pointer": "/original_assertion/object_category",
                   "original_category": "biolink:SyntheticProcess", "source_entity": "biolink:SyntheticProcess",
                   "relationship": "DECLARED_CATEGORY_NOT_ENDPOINT_IDENTITY"},
               "prefix_context": {"manifest_sha256": sha("manifest"),
                   "manifest_profile": "edgemech-biolink-prefix-context/v1",
                   "prefix_policy": "declared-maps-first-wins-local-override/v1",
                   "maps": [{"name": "semweb_context", "sha256": sha("map")}], "result_sha256": sha("prefix-result")},
               "replay": {"implementation_sha256": sha("category-implementation"),
                   "category_facts_sha256": sha("category-facts"), "category_definition_sha256": sha("category-definition"),
                   "context_sha256": sha("category-context")}, "explanation": explanation}
    registration = {"profile": contract.PROFILE, "registration_id": "synthetic-category-registration",
                    "status": "SCOPED_REVIEW_RECORD_NOT_NATIVE_ADMISSION", "binding": deepcopy(binding),
                    "coverage": [cell()], "endpoint": None, "semantic_comparisons": [],
                    **{key: review() for key in contract.REVIEW_FIELDS}}
    policy = {**ep, "profile": contract.POLICY_PROFILE, "policy_id": "synthetic-category-policy",
              "replay_implementation_sha256s": [sha("category-implementation")]}
    result = [binding, registration, policy, endpoint, qualification]
    anchor_endpoint(result)
    registration["semantic_comparisons"] = [comparison(result)]
    return result


def arguments(records, synchronize=True):
    binding, registration, policy, endpoint, qualification = deepcopy(records)
    if synchronize:
        registration["binding"] = deepcopy(binding)
    raw = encoded(registration)
    policy["registrations"] = [{"registration_id": registration["registration_id"], "sha256": base._digest(raw)}]
    policy_raw = encoded(policy)
    return dict(registration_raw=raw, policy_raw=policy_raw, expected_registration_sha256=base._digest(raw),
                expected_policy_sha256=base._digest(policy_raw), binding=binding,
                endpoint_binding=endpoint, endpoint_qualification=qualification)


def check(records, **kwargs):
    return contract.validate_category_authority_qualification(**arguments(records, **kwargs))


def test_valid_exact_category_requires_actual_endpoint_and_keeps_no_admission(records):
    Draft202012Validator.check_schema(contract.SCHEMA)
    result = check(records)
    assert result["entity"] == "EX:object"
    assert result["category"] == "biolink:SyntheticProcess"
    assert result["original_fields"] == records[0]["packet_binding"]["original_fields"]
    assert result["eligible_coverage"] == records[1]["coverage"]
    assert result["native_profile_admitted"] is result["scientific_approval"] is False
    assert result["complete_source_report"] is False
    assert result["verified_quotes"] == result["calibration_credit"] == result["production_credit"] == 0
    assert result["original_generating_version"] == "NOT_ESTABLISHED"


@pytest.mark.parametrize("disposition,support", [("CONTEXT_ONLY", "context_only"), ("CONTEXT_ONLY", "unknown"),
                                               ("PARTIAL", "partial"), ("PARTIAL", "context_only"), ("PARTIAL", "unknown")])
def test_context_partial_without_endpoint_never_eligible(records, disposition, support):
    registration = records[1]
    registration["endpoint"] = None
    registration["semantic_comparisons"] = []
    registration["coverage"][0].update(disposition=disposition, scope="context" if disposition == "CONTEXT_ONLY" else "partial",
                                        support=support, review_receipt_sha256=None)
    for key in contract.REVIEW_FIELDS:
        registration[key].update(status="UNESTABLISHED", review_receipt_sha256=None)
    records[3:] = [None, None]
    result = check(records)
    assert result["eligible_coverage"] == []
    assert result["context_coverage"] == registration["coverage"]


def test_opposing_exact_cells_preserve_support_for_conflict_reducer(records):
    negative = deepcopy(records[1]["coverage"][0])
    negative.update(coverage_id="opposing-category-fit", support="refutes")
    records[1]["coverage"].append(negative)
    records[1]["semantic_comparisons"].append(comparison(records, negative))
    assert [x["support"] for x in check(records)["eligible_coverage"]] == ["supports", "refutes"]


@pytest.mark.parametrize("name", contract.REVIEW_FIELDS)
def test_each_review_is_required_for_exact(records, name):
    records[1][name].update(status="UNESTABLISHED", review_receipt_sha256=None)
    with pytest.raises(contract.QualificationError, match="requires independent"):
        check(records)


@pytest.mark.parametrize("source", ["category", "map"])
@pytest.mark.parametrize("index", range(4))
def test_original_source_instance_copies_refuse(records, source, index):
    target = records[0]["source"] if source == "category" else records[0]["prefix_context"]["maps"][0]
    target["sha256"] = records[0]["packet_binding"]["source_instances"][index]["sha256"]
    records[1]["semantic_comparisons"] = [comparison(records)]
    with pytest.raises(contract.QualificationError, match="source-instance copy"):
        check(records)


@pytest.mark.parametrize("field,value", [("original_field", "subject"), ("entity", "biolink:SyntheticProcess")])
def test_category_is_not_endpoint_or_other_role(records, field, value):
    records[0][field] = value
    with pytest.raises(contract.QualificationError):
        check(records)


def test_exact_without_registered_endpoint_refuses(records):
    records[1]["endpoint"] = None
    records[3:] = [None, None]
    with pytest.raises(contract.QualificationError, match="requires actual endpoint witnesses"):
        check(records)


@pytest.mark.parametrize("field,value", [("packet_pointer", "/original_assertion/object"),
                                        ("source_entity", "biolink:Other"), ("relationship", "SAME_IDENTITY")])
def test_exact_category_pointer_and_entity(records, field, value):
    records[0]["category_reference"][field] = value
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("field,value", [("axis", "subject_node"), ("dimension", "definition"),
                                        ("purpose", "identity"), ("semantic_role", "predicate"),
                                        ("original_id", "biolink:SyntheticProcess"), ("support", "context_only")])
def test_category_cell_cannot_supply_other_dimensions(records, field, value):
    records[1]["coverage"][0][field] = value
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("damage", ["missing", "qualification_missing", "binding_digest", "qualification_digest",
                                    "object", "occurrence", "predicate", "closure", "qualification_entity",
                                    "admission", "bool_counter", "float_counter", "not_exact"])
def test_endpoint_actual_binding_is_not_a_submitted_expected_result(records, damage):
    endpoint, qualification = records[3:]
    if damage == "missing":
        records[3] = None
    elif damage == "qualification_missing":
        records[4] = None
    elif damage.endswith("digest"):
        records[1]["endpoint"][damage.replace("digest", "sha256")] = sha("wrong")
    else:
        if damage == "object":
            endpoint["packet_binding"]["original_fields"]["object"] = endpoint["entity"] = "EX:other"
        elif damage in {"occurrence", "predicate", "closure"}:
            if damage == "occurrence":
                endpoint["packet_binding"]["occurrence_id"] = "urn:other"
            elif damage == "predicate":
                endpoint["packet_binding"]["original_fields"]["predicate"] = "biolink:other"
            else:
                endpoint["packet_binding"]["source_instances"][-1]["sha256"] = sha("different-body")
        elif damage == "qualification_entity":
            qualification["entity"] = "EX:other"
        elif damage == "admission":
            qualification["scientific_approval"] = True
        elif damage in {"bool_counter", "float_counter"}:
            qualification["verified_quotes"] = False if damage == "bool_counter" else 0.0
        else:
            qualification["eligible_coverage"][0].update(disposition="PARTIAL", scope="partial")
        anchor_endpoint(records)
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("missing", ["identity", "definition", "definition_replay", "wrong_scope"])
def test_exact_requires_endpoint_identity_and_definition(records, missing):
    if missing == "definition_replay":
        records[3]["replay"]["definition_sha256"] = None
    elif missing == "wrong_scope":
        records[4]["eligible_coverage"][0]["assertion_scope"] = "Only a convenient local part."
    else:
        records[4]["eligible_coverage"] = [x for x in records[4]["eligible_coverage"] if x["purpose"] != missing]
    anchor_endpoint(records)
    records[1]["semantic_comparisons"] = [comparison(records)]
    with pytest.raises(contract.QualificationError, match="Endpoint actual definition|lacks actual endpoint"):
        check(records)


@pytest.mark.parametrize("field", ["category_binding_sha256", "endpoint_binding_sha256", "endpoint_qualification_sha256",
                                  "category_context_sha256", "endpoint_context_sha256", "category_version",
                                  "endpoint_version", "assertion_scope", "support"])
def test_semantic_comparison_binds_actual_contexts_versions_and_scope(records, field):
    item = records[1]["semantic_comparisons"][0]
    item[field] = {"kind": "embedded", "value": "2"} if field.endswith("version") else (
        "refutes" if field == "support" else "Different whole assertion." if field == "assertion_scope" else sha("wrong"))
    with pytest.raises(contract.QualificationError, match="Semantic comparison differs"):
        check(records)


@pytest.mark.parametrize("damage", ["missing", "orphan", "duplicate", "unrecognized", "coverage_receipt", "empty_interpretation"])
def test_semantic_comparison_is_explicit_and_policy_recognized(records, damage):
    registration = records[1]
    item = registration["semantic_comparisons"][0]
    if damage == "missing":
        registration["semantic_comparisons"] = []
    elif damage == "orphan":
        item["coverage_id"] = "unrelated-cell"
    elif damage == "duplicate":
        registration["semantic_comparisons"].append(deepcopy(item))
    elif damage == "unrecognized":
        item["review_receipt_sha256"] = sha("unrecognized")
    elif damage == "coverage_receipt":
        item["review_receipt_sha256"] = sha("review")
    else:
        item["interpretation"] = ""
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("damage", ["map_duplicate", "map_unknown", "format", "snapshot", "generating", "missing_definition", "extra_field"])
def test_unsupported_or_incomplete_source_context_refuses(records, damage):
    binding = records[0]
    if damage == "map_duplicate":
        binding["prefix_context"]["maps"].append(deepcopy(binding["prefix_context"]["maps"][0]))
    elif damage == "map_unknown":
        binding["prefix_context"]["maps"][0]["name"] = "ambient_context"
    elif damage == "format":
        binding["source"]["format"] = "paper"
    elif damage == "snapshot":
        binding["source"]["version"]["kind"] = "content_snapshot"
    elif damage == "generating":
        binding["source"]["original_generating_version"] = "ESTABLISHED"
    elif damage == "missing_definition":
        binding["replay"]["category_definition_sha256"] = None
    else:
        binding["self_authorized"] = True
    with pytest.raises(contract.QualificationError):
        check(records)


@pytest.mark.parametrize("field", ["context", "release", "maps", "explanation", "original_predicate"])
def test_caller_actual_binding_drift_is_not_restamped(records, field):
    binding = records[0]
    if field == "context":
        binding["replay"]["context_sha256"] = sha("changed")
    elif field == "release":
        binding["source"]["version"]["value"] = "2"
    elif field == "maps":
        binding["prefix_context"]["maps"][0]["sha256"] = sha("changed")
    elif field == "explanation":
        binding["explanation"]["text_sha256"] = sha("changed")
    else:
        binding["packet_binding"]["original_fields"]["predicate"] = "biolink:other"
    with pytest.raises(contract.QualificationError, match="Caller-derived category binding differs"):
        check(records, synchronize=False)


@pytest.mark.parametrize("key", ["expected_registration_sha256", "expected_policy_sha256"])
def test_expected_trust_anchor_is_independently_supplied(records, key):
    args = arguments(records)
    args[key] = sha("wrong")
    with pytest.raises(contract.QualificationError, match="trust anchor"):
        contract.validate_category_authority_qualification(**args)


@pytest.mark.parametrize("member", ["review_receipt_sha256s", "replay_implementation_sha256s"])
def test_policy_recognizes_actual_receipts_and_implementation(records, member):
    records[2][member] = [sha("wrong")]
    with pytest.raises(contract.QualificationError, match="outside"):
        check(records)


def test_policy_preflight_and_duplicate_registration(records):
    args = arguments(records)
    policy = contract.validate_category_policy(args["policy_raw"], args["expected_policy_sha256"])
    policy["registrations"].append(deepcopy(policy["registrations"][0]))
    raw = encoded(policy)
    with pytest.raises(contract.QualificationError, match="Duplicate"):
        contract.validate_category_policy(raw, base._digest(raw))


@pytest.mark.parametrize("raw", [b'{"profile":1,"profile":2}', b'{"x":NaN}', b'\xff', b'[]', b'{}'])
def test_strict_json_refuses(raw):
    with pytest.raises(contract.QualificationError):
        contract.validate_category_policy(raw, base._digest(raw))
