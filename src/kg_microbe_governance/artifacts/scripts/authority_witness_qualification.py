"""Closed authority witness qualification contract; no native admission.

Purpose/date: shared successor boundary for EdgeMech issues220/228/267, 2026-11-30.
Inputs are exact registration/policy bytes and caller-derived packet/source/replay
bindings. Expected digests MUST come from an independently trusted frozen caller,
not from the submitted sidecar. Outputs are scoped mechanical eligibility only.
This module performs no source parsing, acquisition, writes, signing or scientific
assessment. Hash equality cannot authenticate an origin or a review by itself.
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from importlib.resources import files

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

PROFILE = "kg-microbe-authority-witness-qualification/v1"
POLICY_PROFILE = "kg-microbe-authority-qualification-policy/v1"
MAX_BYTES = 256 * 1024
FIELD_ROLES = {"subject": "subject", "predicate": "predicate",
               "relation": "predicate", "object": "object"}
ROLE_AXES = {"subject": "subject_node", "predicate": "relation", "object": "object_node"}
MODEL_DIMENSIONS = {
    "subject": {"identity", "definition", "label", "category_fit", "rank_or_type", "authority_version"},
    "object": {"identity", "definition", "label", "category_fit", "rank_or_type", "authority_version"},
    "predicate": {"definition", "direction", "domain_range", "specificity", "qualifiers"},
}
SCHEMA = json.loads(files("kg_microbe_governance").joinpath(
    "artifacts/schema/authority_witness_qualification.yaml").read_text(encoding="utf-8"))
HASH = re.compile(r"[0-9a-f]{64}")


class QualificationError(ValueError):
    """A scoped qualification differs from the independently pinned boundary."""


def require(condition, message):
    if not condition:
        raise QualificationError(message)


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON key")
        result[key] = value
    return result


def _nonfinite(value):
    raise QualificationError("Nonfinite JSON constant: " + value)


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise QualificationError("Expected finite JSON binding") from exc


def _validate(value, kind):
    try:
        Draft202012Validator({**SCHEMA, "$ref": "#/$defs/" + kind}).validate(value)
    except (SchemaError, ValidationError, TypeError, ValueError, RecursionError) as exc:
        # Schema errors and malformed caller values must fail closed, not become eligibility.
        raise QualificationError("Invalid closed " + kind + ": " + str(exc).splitlines()[0]) from exc
    return value


def _load(raw, expected, kind):
    require(type(expected) is str and HASH.fullmatch(expected) is not None,
            "Expected independently supplied " + kind + " digest")
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "Expected bounded " + kind + " bytes")
    require(_digest(raw) == expected, kind + " digest differs from expected trust anchor")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_nonfinite)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise QualificationError("Malformed " + kind + " JSON") from exc
    return _validate(value, kind)


def _packet(binding):
    packet = binding["packet_binding"]
    instances = packet["source_instances"]
    keys = [(item["role"], item["locator"]) for item in instances]
    require(len(keys) == len(set(keys)), "Duplicate source-instance locator")
    roles = [item["role"] for item in instances]
    require(roles.count("packet") == 1
            and {"packet_input", "embedded_source_text"} <= set(roles),
            "Incomplete caller-derived packet/input/embedded-body closure")
    require(binding["entity"] == packet["original_fields"][binding["original_field"]],
            "Selected entity differs from exact original field")
    require(binding["source"]["sha256"] not in {item["sha256"] for item in instances},
            "Original source-instance copy is not independent authority")


def _review(review, permitted):
    if review["status"] == "INDEPENDENTLY_REVIEWED":
        require(review["review_receipt_sha256"] in permitted,
                "Review receipt is outside the independently pinned policy")
        return True
    require(review["review_receipt_sha256"] is None,
            "Unestablished review must not claim a review receipt")
    return False


def _coverage(item, binding, permitted, prerequisites):
    field = binding["original_field"]
    role = FIELD_ROLES[field]
    require(item["original_field"] == field
            and item["original_id"] == binding["entity"]
            and item["semantic_role"] == role,
            "Coverage differs from exact original field/entity/role")
    purpose, dimension = item["purpose"], item["dimension"]
    if purpose == "source_report":
        require(item["axis"] == "claim" and dimension in {"identity", "definition"},
                "Source-report coverage requires claim identity/definition role")
    else:
        require(item["axis"] == ROLE_AXES[role], "Coverage axis differs from original role")
    if purpose == "identity" or (purpose == "source_report" and dimension == "identity"):
        require(role in {"subject", "object"} and dimension == "identity",
                "Identity coverage requires a subject or object identity witness")
    elif purpose == "definition":
        require(dimension == "definition", "Definition coverage requires definition dimension")
    elif purpose == "modeling":
        require(dimension in MODEL_DIMENSIONS[role], "Unsupported modeling dimension for role")
    if dimension == "definition":
        require(binding["replay"]["definition_sha256"] is not None,
                "Definition coverage lacks actual definition replay binding")
    expected_scope = {"CONTEXT_ONLY": "context", "PARTIAL": "partial", "QUALIFIED_EXACT": "exact"}
    require(item["scope"] == expected_scope[item["disposition"]], "Coverage disposition/scope mismatch")
    if item["disposition"] == "QUALIFIED_EXACT":
        require(prerequisites, "Qualified coverage requires independent origin, independence and authorship")
        require(item["review_receipt_sha256"] in permitted,
                "Qualified coverage lacks an independently pinned semantic review")
        return True
    require(item["review_receipt_sha256"] is None or item["review_receipt_sha256"] in permitted,
            "Context/partial review receipt is outside policy")
    return False


def validate_authority_qualification(
    registration_raw: bytes, policy_raw: bytes, *,
    expected_registration_sha256: str, expected_policy_sha256: str, binding: dict,
) -> dict:
    """Compare scoped records to caller-derived data and independent expected pins.

    The caller must validate/reconstruct its original packet, derive the complete
    source-instance closure, replay actual authority facts/definition context and
    hash the actual independently authored explanation before supplying binding.
    The expected policy pin must be independently recognized, not copied from
    registration or arbitrary user content. This is a trusted-caller contract,
    not cryptographic attestation or a native-profile activation mechanism.
    """
    registration = _load(registration_raw, expected_registration_sha256, "registration")
    policy = _load(policy_raw, expected_policy_sha256, "policy")
    _validate(binding, "binding")
    require(_canonical(binding) == _canonical(registration["binding"]),
            "Caller-derived binding differs from registration")
    entries = policy["registrations"]
    require(len({entry["registration_id"] for entry in entries}) == len(entries),
            "Duplicate registration ID in policy")
    require({"registration_id": registration["registration_id"],
             "sha256": expected_registration_sha256} in entries,
            "Registration is outside independently pinned policy")
    require(binding["replay"]["implementation_sha256"] in policy["replay_implementation_sha256s"],
            "Replay implementation is outside independently pinned policy")
    _packet(binding)
    source = binding["source"]
    expected_role = ("inspected_retained_release" if source["version"]["kind"] == "embedded"
                     else "inspected_content_snapshot")
    require(source["version_role"] == expected_role, "Inspected version role mismatch")
    if source["version"]["kind"] == "content_snapshot":
        require(source["version"]["value"] == source["sha256"], "Content snapshot version mismatch")
    if binding["replay"]["definition_sha256"] is not None:
        require(source["format"] in {"obo_term_links", "biolink_model_fields"},
                "Unsupported definition replay format")
    permitted = set(policy["review_receipt_sha256s"])
    reviews = [_review(registration[key], permitted)
               for key in ("source_origin", "independence", "explanation_authorship")]
    coverage = registration["coverage"]
    require(len({item["coverage_id"] for item in coverage}) == len(coverage),
            "Duplicate coverage ID")
    eligible: list[dict] = []
    contextual: list[dict] = []
    for item in coverage:
        target = eligible if _coverage(item, binding, permitted, all(reviews)) else contextual
        target.append(deepcopy(item))
    for item in eligible:
        if item["purpose"] == "source_report":
            require(any(other["purpose"] == item["dimension"]
                        and other["original_field"] == item["original_field"]
                        and other["assertion_scope"] == item["assertion_scope"]
                        for other in eligible),
                    "Source-report role lacks corresponding qualified identity/definition")
    return {
        "profile": PROFILE, "status": "QUALIFICATION_CONTRACT_CHECKED_NOT_NATIVE_ADMISSION",
        "registration_id": registration["registration_id"],
        "registration_sha256": expected_registration_sha256,
        "policy_id": policy["policy_id"], "policy_sha256": expected_policy_sha256,
        "protocol_id": policy["protocol_id"], "binding_sha256": _digest(_canonical(binding)),
        "occurrence_id": binding["packet_binding"]["occurrence_id"],
        "original_fields": deepcopy(binding["packet_binding"]["original_fields"]),
        "source_sha256": source["sha256"], "original_field": binding["original_field"],
        "entity": binding["entity"], "eligible_coverage": eligible, "context_coverage": contextual,
        "complete_source_report": False, "original_generating_version": "NOT_ESTABLISHED",
        "verified_quotes": 0, "native_profile_admitted": False, "scientific_approval": False,
        "calibration_credit": 0, "production_credit": 0,
        "quotation_or_license_disposition": "UNCHANGED_EXTERNAL_OBLIGATIONS",
        "trust_limit": "Expected pins and actual replay/closure are supplied by a trusted caller; "
                       "no cryptographic origin, authorship or review authentication is performed",
    }
