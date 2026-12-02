"""Prospective union-specific role qualification; no native admission.

Purpose/date: additive shared source unit for EdgeMech issues220/228/267,
2026-12-01. Consume exact independently pinned registration/policy bytes and a
caller-derived original packet, actual definition/bridge/context replay and
authored explanation. No parsing of authority bodies, inference, acquisition,
canonical writes or runtime activation occurs here. Expected pins cannot obtain
their trust from the submitted records themselves. Digest equality alone does
not authenticate origin, independence, authorship or semantic completeness.
"""
from __future__ import annotations

import json
from copy import deepcopy
from importlib.resources import files

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from . import authority_witness_qualification as base

PROFILE = "kg-microbe-authority-role-union-witness-qualification/v1-candidate"
POLICY_PROFILE = "kg-microbe-authority-role-union-qualification-policy/v1-candidate"
SCHEMA = json.loads(files("kg_microbe_governance").joinpath(
    "artifacts/schema/authority_role_union_witness_qualification.yaml").read_text(encoding="utf-8"))
QualificationError = base.QualificationError
REVIEW_FIELDS = ("source_origin", "independence", "explanation_authorship",
                 "bridge_origin", "bridge_independence")


def _validate(value, kind):
    try:
        Draft202012Validator({**SCHEMA, "$ref": "#/$defs/" + kind}).validate(value)
    except (SchemaError, ValidationError, TypeError, ValueError, RecursionError) as exc:
        raise QualificationError("Invalid closed role " + kind + ": " + str(exc).splitlines()[0]) from exc
    return value


def _load(raw, expected, kind):
    base.require(type(expected) is str and base.HASH.fullmatch(expected) is not None,
                 "Expected independently supplied role " + kind + " digest")
    base.require(type(raw) is bytes and 0 < len(raw) <= base.MAX_BYTES,
                 "Expected bounded role " + kind + " bytes")
    base.require(base._digest(raw) == expected, "Role " + kind + " digest differs from trust anchor")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=base._unique,
                           parse_constant=base._nonfinite)
        base._canonical(value)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise QualificationError("Malformed role " + kind + " JSON") from exc
    return _validate(value, kind)


def validate_role_policy(raw: bytes, expected_policy_sha256: str) -> dict:
    """Read a separately anchored closed policy without inventing a registration."""
    policy = _load(raw, expected_policy_sha256, "policy")
    entries = policy["registrations"]
    base.require(len({entry["registration_id"] for entry in entries}) == len(entries),
                 "Duplicate role registration ID in policy")
    return policy


def _role_binding(binding):
    # Preserve existing exact original field and caller-derived source closure.
    base._packet(binding)
    definition = binding["role_definition"]
    bridge = definition["bridge"]
    base.require(bridge["original_id"] == binding["entity"]
                 and bridge["entry_locator"]["entry_original_id"] == binding["entity"],
                 "Bridge does not bind the exact original relation identifier")
    base.require(bridge["source_entity"] == definition["source_entity"]
                 and definition["definition_locator"]["property_iri"] == definition["source_entity"],
                 "Bridge and definition refer to different source entities")
    excluded = {item["sha256"] for item in binding["packet_binding"]["source_instances"]}
    base.require(bridge["sha256"] not in excluded,
                 "Original source-instance copy is not an independent bridge")
    base.require(bridge["sha256"] != binding["source"]["sha256"],
                 "Bridge and RDF definition require distinct replayed source representations")


def validate_role_authority_qualification(
    registration_raw: bytes, policy_raw: bytes, *,
    expected_registration_sha256: str, expected_policy_sha256: str, binding: dict,
) -> dict:
    """Check narrowly scoped relation coverage against independently held anchors.

    The caller must reconstruct the complete original packet/input/embedded-body
    closure, replay actual RO definition/restrictive context and explicit bridge,
    and bind the full typed replay plus authored explanation. A submitted replay
    hash or prefix mapping is not that execution. The separate policy pin must
    already be trusted; this function does not create or register that authority.
    """
    registration = _load(registration_raw, expected_registration_sha256, "registration")
    policy = validate_role_policy(policy_raw, expected_policy_sha256)
    _validate(binding, "binding")
    base.require(base._canonical(binding) == base._canonical(registration["binding"]),
                 "Caller-derived role binding differs from registration")
    base.require({"registration_id": registration["registration_id"],
                  "sha256": expected_registration_sha256} in policy["registrations"],
                 "Role registration is outside independently pinned policy")
    base.require(binding["replay"]["implementation_sha256"] in policy["replay_implementation_sha256s"],
                 "Role replay implementation is outside independently pinned policy")
    _role_binding(binding)
    permitted = set(policy["review_receipt_sha256s"])
    prerequisites = all([base._review(registration[key], permitted) for key in REVIEW_FIELDS])
    coverage = registration["coverage"]
    base.require(len({item["coverage_id"] for item in coverage}) == len(coverage),
                 "Duplicate role coverage ID")
    eligible: list[dict] = []
    contextual: list[dict] = []
    for item in coverage:
        # The new closed schema admits relation-only definition/modeling cells.
        # Source-report coverage is definition only; no endpoint/claim identity.
        base.require(item["purpose"] != "source_report" or item["dimension"] == "definition",
                     "Role source-report coverage is definition only")
        exact = base._coverage(item, binding, permitted, prerequisites)
        (eligible if exact else contextual).append(deepcopy(item))
    for item in eligible:
        if item["purpose"] == "source_report":
            base.require(any(other["purpose"] == "definition"
                             and other["original_field"] == item["original_field"]
                             and other["assertion_scope"] == item["assertion_scope"]
                             for other in eligible),
                         "Role source-report lacks corresponding qualified definition")
    return {
        "profile": PROFILE, "status": "ROLE_QUALIFICATION_CONTRACT_CHECKED_NOT_NATIVE_ADMISSION",
        "registration_id": registration["registration_id"], "registration_sha256": expected_registration_sha256,
        "policy_id": policy["policy_id"], "policy_sha256": expected_policy_sha256,
        "protocol_id": policy["protocol_id"], "binding_sha256": base._digest(base._canonical(binding)),
        "occurrence_id": binding["packet_binding"]["occurrence_id"],
        "original_fields": deepcopy(binding["packet_binding"]["original_fields"]),
        "original_field": binding["original_field"], "entity": binding["entity"],
        "source_entity": binding["role_definition"]["source_entity"],
        "source_sha256": binding["source"]["sha256"],
        "bridge_source_sha256": binding["role_definition"]["bridge"]["sha256"],
        "eligible_coverage": eligible, "context_coverage": contextual,
        "complete_source_report": False, "original_generating_version": "NOT_ESTABLISHED",
        "bridge_version_role": "INSPECTED_BRIDGE_REPRESENTATION_ONLY_NOT_GENERATING_RELEASE",
        "verified_quotes": 0, "native_profile_admitted": False, "scientific_approval": False,
        "calibration_credit": 0, "production_credit": 0,
        "quotation_or_license_disposition": "UNCHANGED_EXTERNAL_OBLIGATIONS",
        "trust_limit": "Actual packet/source/bridge/context replay and recognized policy anchors come from "
                       "an independent trusted caller; this is not source-origin or review authentication",
    }
