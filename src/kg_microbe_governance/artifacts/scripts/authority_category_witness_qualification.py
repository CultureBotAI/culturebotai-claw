"""Closed category-fit qualification; no endpoint substitution or native admission.

Purpose/date: EdgeMech issues220/228/267, 2026-12-01. Exact registration and
policy bytes are compared to independently trusted caller pins. The caller must
derive the original packet/category and replay complete category/map context;
optional endpoint values must be actual outputs of the unchanged fact composer.
This module does not parse sources, authenticate reviews, acquire evidence, run
scientific assessment or write records. Hashes alone establish none of those.
"""
from __future__ import annotations

import json
from copy import deepcopy
from importlib.resources import files

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from . import authority_witness_qualification as base

PROFILE = "kg-microbe-authority-category-witness-qualification/v1"
POLICY_PROFILE = "kg-microbe-authority-category-qualification-policy/v1"
QualificationError = base.QualificationError
REVIEW_FIELDS = ("source_origin", "independence", "explanation_authorship",
                 "prefix_origin", "prefix_independence")
SCHEMA = json.loads(files("kg_microbe_governance").joinpath(
    "artifacts/schema/authority_category_witness_qualification.yaml").read_text(encoding="utf-8"))


def _validate(value, kind):
    try:
        base._canonical(value)
        Draft202012Validator({**SCHEMA, "$ref": "#/$defs/" + kind}).validate(value)
    except (SchemaError, ValidationError, TypeError, ValueError, RecursionError) as exc:
        raise QualificationError("Invalid closed category " + kind + ": " + str(exc).splitlines()[0]) from exc
    return value


def _load(raw, expected, kind):
    base.require(type(expected) is str and base.HASH.fullmatch(expected) is not None,
                 "Expected independently supplied category " + kind + " digest")
    base.require(type(raw) is bytes and 0 < len(raw) <= base.MAX_BYTES,
                 "Expected bounded category " + kind + " bytes")
    base.require(base._digest(raw) == expected, "Category " + kind + " digest differs from trust anchor")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=base._unique,
                           parse_constant=base._nonfinite)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise QualificationError("Malformed category " + kind + " JSON") from exc
    return _validate(value, kind)


def validate_category_policy(raw: bytes, expected_policy_sha256: str) -> dict:
    """Validate the separate closed category policy without creating authority."""
    policy = _load(raw, expected_policy_sha256, "policy")
    base.require(len({item["registration_id"] for item in policy["registrations"]})
                 == len(policy["registrations"]), "Duplicate category registration ID")
    return policy


def _category(binding):
    base._packet(binding)
    category = binding["category_reference"]
    base.require(category["original_category"] == category["source_entity"],
                 "Category source entity differs from caller-derived original category")
    base.require(category["original_category"].startswith("biolink:")
                 and len(category["original_category"]) > len("biolink:"),
                 "Expected exact original Biolink category identifier")
    maps = binding["prefix_context"]["maps"]
    base.require(len({item["name"] for item in maps}) == len(maps), "Duplicate prefix-map name")
    excluded = {item["sha256"] for item in binding["packet_binding"]["source_instances"]}
    base.require(all(item["sha256"] not in excluded for item in maps),
                 "Original source-instance copy is not an independent prefix map")


def _endpoint(registration, binding, endpoint_binding, endpoint_qualification):
    expected = registration["endpoint"]
    if expected is None:
        base.require(endpoint_binding is None and endpoint_qualification is None,
                     "Unexpected endpoint input outside category registration")
        return None
    base.require(type(endpoint_binding) is dict and type(endpoint_qualification) is dict,
                 "Registered endpoint requires actual binding and qualification")
    base._validate(endpoint_binding, "binding")
    base._packet(endpoint_binding)
    _validate(endpoint_qualification, "endpoint_qualification")
    for name, actual in (("binding_sha256", endpoint_binding),
                         ("qualification_sha256", endpoint_qualification)):
        base.require(base._digest(base._canonical(actual)) == expected[name],
                     "Actual endpoint " + name + " differs from registration")
    base.require(base._canonical(endpoint_binding["packet_binding"])
                 == base._canonical(binding["packet_binding"])
                 and endpoint_binding["original_field"] == "object"
                 and endpoint_binding["entity"] == binding["entity"],
                 "Endpoint differs from original object/occurrence/source closure")
    checks = {"binding_sha256": expected["binding_sha256"],
              "occurrence_id": binding["packet_binding"]["occurrence_id"],
              "original_fields": binding["packet_binding"]["original_fields"],
              "original_field": "object", "entity": binding["entity"],
              "source_sha256": endpoint_binding["source"]["sha256"]}
    base.require(all(base._canonical(endpoint_qualification[key]) == base._canonical(value)
                     for key, value in checks.items()), "Endpoint qualification differs from actual binding")
    for key in ("native_profile_admitted", "scientific_approval", "complete_source_report"):
        base.require(endpoint_qualification[key] is False, "Endpoint qualification admission flags differ")
    for key in ("verified_quotes", "calibration_credit", "production_credit"):
        base.require(type(endpoint_qualification[key]) is int and endpoint_qualification[key] == 0,
                     "Endpoint qualification counters differ")
    for item in endpoint_qualification["eligible_coverage"]:
        base.require(item["disposition"] == "QUALIFIED_EXACT" and item["scope"] == "exact",
                     "Endpoint eligible coverage is not exact")
    return endpoint_binding, endpoint_qualification


def _semantic(item, comparison, binding, endpoint, expected, permitted):
    base.require(endpoint is not None, "Exact category fit requires actual endpoint witnesses")
    endpoint_binding, qualification = endpoint
    base.require(endpoint_binding["replay"]["definition_sha256"] is not None,
                 "Endpoint actual definition replay is missing")
    # This boundary is deliberately separate from administrative review/hash checks.
    for purpose in ("identity", "definition"):
        base.require(any(cell["purpose"] == purpose and cell["dimension"] == purpose
                         and cell["original_field"] == "object"
                         and cell["original_id"] == binding["entity"]
                         and cell["semantic_role"] == "object" and cell["axis"] == "object_node"
                         and cell["disposition"] == "QUALIFIED_EXACT" and cell["scope"] == "exact"
                         and cell["assertion_scope"] == item["assertion_scope"]
                         for cell in qualification["eligible_coverage"]),
                     "Exact category fit lacks actual endpoint " + purpose + " capability")
    base.require(comparison is not None, "Exact category fit requires semantic comparison")
    base.require(comparison["review_receipt_sha256"] in permitted
                 and item["review_receipt_sha256"] == comparison["review_receipt_sha256"],
                 "Semantic comparison receipt is outside policy or coverage")
    facts = {"coverage_id": item["coverage_id"],
             "category_binding_sha256": base._digest(base._canonical(binding)),
             "endpoint_binding_sha256": expected["binding_sha256"],
             "endpoint_qualification_sha256": expected["qualification_sha256"],
             "category_context_sha256": binding["replay"]["context_sha256"],
             "endpoint_context_sha256": endpoint_binding["replay"]["context_sha256"],
             "category_version": binding["source"]["version"],
             "endpoint_version": endpoint_binding["source"]["version"],
             "assertion_scope": item["assertion_scope"], "support": item["support"]}
    base.require(all(base._canonical(comparison[key]) == base._canonical(value)
                     for key, value in facts.items()), "Semantic comparison differs from actual contexts/scope/support")


def validate_category_authority_qualification(
    registration_raw: bytes, policy_raw: bytes, *, expected_registration_sha256: str,
    expected_policy_sha256: str, binding: dict, endpoint_binding=None, endpoint_qualification=None,
) -> dict:
    """Check only object/category_fit cells with independently supplied trust pins.

    Endpoint objects are trusted-caller actual composer outputs, never submitted
    expected results. A pinned policy recognizes semantic interpretation records;
    this pure mechanical validator cannot authenticate an author or assess whether
    prose is scientifically adequate. It cannot turn a category into an endpoint.
    """
    registration = _load(registration_raw, expected_registration_sha256, "registration")
    policy = validate_category_policy(policy_raw, expected_policy_sha256)
    _validate(binding, "binding")
    base.require(base._canonical(binding) == base._canonical(registration["binding"]),
                 "Caller-derived category binding differs from registration")
    base.require({"registration_id": registration["registration_id"],
                  "sha256": expected_registration_sha256} in policy["registrations"],
                 "Category registration is outside independently pinned policy")
    base.require(binding["replay"]["implementation_sha256"] in policy["replay_implementation_sha256s"],
                 "Category replay implementation is outside policy")
    _category(binding)
    endpoint = _endpoint(registration, binding, endpoint_binding, endpoint_qualification)
    permitted = set(policy["review_receipt_sha256s"])
    prerequisites = all([base._review(registration[key], permitted) for key in REVIEW_FIELDS])
    coverage = registration["coverage"]
    base.require(len({item["coverage_id"] for item in coverage}) == len(coverage),
                 "Duplicate category coverage ID")
    comparisons = {item["coverage_id"]: item for item in registration["semantic_comparisons"]}
    base.require(len(comparisons) == len(registration["semantic_comparisons"]),
                 "Duplicate semantic comparison coverage ID")
    exact_ids = {item["coverage_id"] for item in coverage if item["disposition"] == "QUALIFIED_EXACT"}
    base.require(set(comparisons) == exact_ids, "Semantic comparisons must name exactly the exact coverage cells")
    eligible: list[dict] = []
    contextual: list[dict] = []
    for item in coverage:
        allowed = {"QUALIFIED_EXACT": {"supports", "refutes"},
                   "PARTIAL": {"partial", "context_only", "unknown"},
                   "CONTEXT_ONLY": {"context_only", "unknown"}}
        base.require(item["support"] in allowed[item["disposition"]], "Category support exceeds coverage scope")
        exact = base._coverage(item, binding, permitted, prerequisites)
        if exact:
            _semantic(item, comparisons.get(item["coverage_id"]), binding, endpoint,
                      registration["endpoint"], permitted)
        (eligible if exact else contextual).append(deepcopy(item))
    return {"profile": PROFILE, "status": "CATEGORY_QUALIFICATION_CONTRACT_CHECKED_NOT_NATIVE_ADMISSION",
            "registration_id": registration["registration_id"], "registration_sha256": expected_registration_sha256,
            "policy_id": policy["policy_id"], "policy_sha256": expected_policy_sha256,
            "protocol_id": policy["protocol_id"], "binding_sha256": base._digest(base._canonical(binding)),
            "occurrence_id": binding["packet_binding"]["occurrence_id"],
            "original_fields": deepcopy(binding["packet_binding"]["original_fields"]),
            "original_field": "object", "entity": binding["entity"],
            "category": binding["category_reference"]["original_category"],
            "source_sha256": binding["source"]["sha256"], "eligible_coverage": eligible,
            "context_coverage": contextual, "complete_source_report": False,
            "original_generating_version": "NOT_ESTABLISHED", "verified_quotes": 0,
            "native_profile_admitted": False, "scientific_approval": False,
            "calibration_credit": 0, "production_credit": 0,
            "quotation_or_license_disposition": "UNCHANGED_EXTERNAL_OBLIGATIONS",
            "trust_limit": "Actual original/category/maps and endpoint replay plus recognized policy/review "
                           "anchors come from an independent trusted caller; no origin or semantic authentication"}
