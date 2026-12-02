"""Inspected SKOS snapshot qualification; no native dispatch or authority issuance.

Prospective shared contract for EdgeMech issues 220/228/267, 2026-12-02.
A trusted caller supplies independently held policy, registration, source,
runtime, packet, replay and explanation anchors. Submitted hashes do not create
that trust. This module does not replay raw sources, authenticate reviewers,
acquire evidence, issue policies or decide scientific correctness.
"""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import date, datetime
from importlib.resources import files

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from . import authority_witness_qualification as base

PROFILE = "kg-microbe-authority-skos-snapshot-qualification/v1"
POLICY_PROFILE = "kg-microbe-authority-skos-snapshot-policy/v1"
SCHEMA = json.loads(files("kg_microbe_governance").joinpath(
    "artifacts/schema/authority_skos_snapshot_qualification.yaml").read_text(encoding="utf-8"))
QualificationError = base.QualificationError
REVIEW_FIELDS = ("source_origin", "independence", "explanation_authorship",
                 "bridge_origin", "bridge_independence")


def _validate(value, kind):
    try:
        Draft202012Validator({**SCHEMA, "$ref": "#/$defs/" + kind}).validate(value)
    except (SchemaError, ValidationError, TypeError, ValueError, RecursionError) as exc:
        raise QualificationError("Invalid closed SKOS snapshot " + kind) from exc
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


def _anchor(observed, expected, label):
    base.require(type(expected) is str and base.HASH.fullmatch(expected) is not None,
                 "Missing independent " + label + " anchor")
    base.require(observed == expected, "Binding differs from independent " + label + " anchor")


def _span(span, size):
    start, end = span["start_byte"], span["end_byte_exclusive"]
    base.require(type(start) is int and type(end) is int
                 and 0 <= start < end <= size and span["bytes"] == end - start,
                 "Snapshot locator exceeds its exact representation")
    return start, end


def _inside(inner, outer):
    base.require(outer[0] <= inner[0] < inner[1] <= outer[1],
                 "Snapshot locator is outside its declared containing node")


def _snapshot(binding):
    source = binding["source"]
    definition = binding["role_definition"]
    bridge = definition["bridge"]
    base.require(source["version"]["value"] == source["sha256"],
                 "Snapshot identity must be the inspected raw digest")
    try:
        retrieved = datetime.fromisoformat(source["retrieved_at"])
        date.fromisoformat(bridge["version"]["date"])
    except ValueError as exc:
        raise QualificationError("Invalid observation or HTML document date") from exc
    base.require(retrieved.utcoffset() is not None, "Retrieval time requires an explicit zone")
    # These dates establish neither RDF release nor original generating version.
    locator = definition["definition_locator"]
    node = _span(locator["node_span"], source["bytes"])
    content = _span(locator["content_span"], source["bytes"])
    _inside(content, node)
    base.require(locator["characters"] <= locator["utf8_bytes"] <= source["bytes"],
                 "Definition lengths exceed the inspected representation")
    entry = bridge["entry_locator"]
    bounds = {key: _span(entry[key], bridge["bytes"]) for key in (
        "compact_token", "full_IRI", "header_row", "URI_row", "contiguous_identity_block")}
    _inside(bounds["compact_token"], bounds["header_row"])
    _inside(bounds["full_IRI"], bounds["URI_row"])
    _inside(bounds["header_row"], bounds["contiguous_identity_block"])
    _inside(bounds["URI_row"], bounds["contiguous_identity_block"])
    base.require(bounds["header_row"][1] <= bounds["URI_row"][0],
                 "Identifier heading must precede its associated URI row")


def validate_skos_snapshot_policy(raw: bytes, expected_policy_sha256: str) -> dict:
    """Read a recognized scope policy; never derive its trust from a registration."""
    policy = _load(raw, expected_policy_sha256, "policy")
    entries = policy["registrations"]
    base.require(len({entry["registration_id"] for entry in entries}) == len(entries),
                 "Duplicate snapshot registration ID in policy")
    base.require(policy["snapshot_scope_policy"]["review_receipt_sha256"]
                 in policy["review_receipt_sha256s"],
                 "Snapshot semantics require a separately pinned scope-policy review")
    return policy


def validate_skos_snapshot_qualification(
    registration_raw: bytes, policy_raw: bytes, *,
    expected_registration_sha256: str, expected_policy_sha256: str,
    expected_binding_sha256: str, expected_packet_binding_sha256: str,
    expected_source_sha256: str, expected_bridge_sha256: str,
    expected_runtime_sha256: str, expected_source_replay_sha256: str,
    expected_bridge_replay_sha256: str, expected_packet_reconstruction_sha256: str,
    expected_explanation_sha256: str, binding: dict,
) -> dict:
    """Check one scope using independently held actual-replay and authority pins.

    The trusted caller must reconstruct the packet and complete original source
    closure; replay the RDF definition/context and HTML association from raw
    bytes; derive this full binding and independently authored explanation; and
    obtain separately recognized registration, policy and review decisions.
    This API cannot tell a forged caller from a genuine one. Matching submitted
    digests or passing synthetic controls supplies none of those prerequisites.
    """
    registration = _load(registration_raw, expected_registration_sha256, "registration")
    policy = validate_skos_snapshot_policy(policy_raw, expected_policy_sha256)
    _validate(binding, "binding")
    _anchor(base._digest(base._canonical(binding)), expected_binding_sha256, "complete binding")
    _anchor(base._digest(base._canonical(binding["packet_binding"])),
            expected_packet_binding_sha256, "original packet")
    _anchor(binding["source"]["sha256"], expected_source_sha256, "RDF source")
    bridge = binding["role_definition"]["bridge"]
    _anchor(bridge["sha256"], expected_bridge_sha256, "HTML source")
    replay = binding["replay"]
    _anchor(replay["implementation_sha256"], expected_runtime_sha256, "runtime")
    _anchor(replay["source_replay_sha256"], expected_source_replay_sha256, "raw RDF replay")
    _anchor(bridge["replay_sha256"], expected_bridge_replay_sha256, "raw HTML association replay")
    _anchor(replay["packet_reconstruction_sha256"],
            expected_packet_reconstruction_sha256, "actual packet reconstruction")
    _anchor(binding["explanation"]["text_sha256"], expected_explanation_sha256, "authored explanation")
    base.require(base._canonical(binding) == base._canonical(registration["binding"]),
                 "Caller-derived snapshot binding differs from registration")
    base.require({"registration_id": registration["registration_id"],
                  "sha256": expected_registration_sha256} in policy["registrations"],
                 "Snapshot registration is outside independently pinned policy")
    base.require(replay["implementation_sha256"] in policy["replay_implementation_sha256s"],
                 "Snapshot replay implementation is outside independently pinned policy")
    _role_binding(binding)
    _snapshot(binding)
    permitted = set(policy["review_receipt_sha256s"])
    prerequisites = all([base._review(registration[key], permitted) for key in REVIEW_FIELDS])
    coverage = registration["coverage"]
    base.require(len({item["coverage_id"] for item in coverage}) == len(coverage),
                 "Duplicate snapshot coverage ID")
    eligible: list[dict] = []
    contextual: list[dict] = []
    for item in coverage:
        base.require(item["purpose"] != "source_report" or item["dimension"] == "definition",
                     "Snapshot source-report coverage is definition only")
        exact = base._coverage(item, binding, permitted, prerequisites)
        (eligible if exact else contextual).append(deepcopy(item))
    for item in eligible:
        if item["purpose"] == "source_report":
            base.require(any(other["purpose"] == "definition"
                             and other["original_field"] == item["original_field"]
                             and other["assertion_scope"] == item["assertion_scope"]
                             for other in eligible),
                         "Snapshot source-report lacks corresponding qualified definition")
    return {
        "profile": PROFILE, "status": "SNAPSHOT_QUALIFICATION_CONTRACT_CHECKED_NOT_NATIVE_ADMISSION",
        "registration_id": registration["registration_id"], "registration_sha256": expected_registration_sha256,
        "policy_id": policy["policy_id"], "policy_sha256": expected_policy_sha256,
        "protocol_id": policy["protocol_id"], "binding_sha256": expected_binding_sha256,
        "occurrence_id": binding["packet_binding"]["occurrence_id"],
        "original_fields": deepcopy(binding["packet_binding"]["original_fields"]),
        "original_field": binding["original_field"], "entity": binding["entity"],
        "source_entity": binding["role_definition"]["source_entity"],
        "source_sha256": binding["source"]["sha256"], "bridge_source_sha256": bridge["sha256"],
        "eligible_coverage": eligible, "context_coverage": contextual,
        "complete_source_report": False, "original_generating_version": "NOT_ESTABLISHED",
        "embedded_ontology_release": None, "source_version_role": "INSPECTED_RETAINED_ARTIFACT_SNAPSHOT",
        "bridge_version_role": "HTML_DOCUMENT_METADATA_ONLY_NOT_RDF_OR_GENERATING_RELEASE",
        "authority_relationship": "SAME_AUTHORITY_DIFFERENT_BYTE_REPRESENTATIONS",
        "independence_inferred_from_distinct_hashes": False,
        "verified_quotes": 0, "native_profile_admitted": False, "scientific_approval": False,
        "calibration_credit": 0, "production_credit": 0,
        "quotation_or_license_disposition": "UNCHANGED_EXTERNAL_OBLIGATIONS",
        "trust_limit": "Actual raw replay, packet reconstruction, authorship and recognized policy/review "
                       "anchors are supplied by an independent trusted caller, not authenticated here",
    }

