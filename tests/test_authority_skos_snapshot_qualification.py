"""Synthetic-only qualification controls; no retained source or actual review is loaded."""
import copy
import hashlib
import json
import unittest

from kg_microbe_governance.artifacts.scripts import (
    authority_skos_snapshot_qualification as candidate,
)


def h(label):
    return hashlib.sha256(("SYNTHETIC:" + label).encode()).hexdigest()


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def span(start, end, label):
    return {"start_byte": start, "end_byte_exclusive": end,
            "bytes": end - start, "sha256": h(label)}


def fixture():
    binding = {
        "entity": "skos:closeMatch", "original_field": "relation",
        "packet_binding": {
            "occurrence_id": "synthetic-occurrence",
            "original_fields": {"subject": "synthetic:subject", "predicate": "biolink:close_match",
                                "relation": "skos:closeMatch", "object": "synthetic:object"},
            "source_instances": [
                {"role": "packet", "locator": "packet.json", "sha256": h("packet")},
                {"role": "packet_input", "locator": "source.json", "sha256": h("input")},
                {"role": "embedded_source_text", "locator": "packet.json#/text", "sha256": h("embedded")},
            ],
        },
        "source": {
            "identity": "synthetic-rdf", "reference": "https://example.org/synthetic.rdf",
            "sha256": h("rdf"), "bytes": 1000, "format": "rdfxml_skos_relation_snapshot",
            "retrieved_at": "2026-01-01T00:00:00+00:00",
            "version": {"kind": "retained_artifact_snapshot", "value": h("rdf"),
                        "embedded_ontology_release": None},
            "version_role": "inspected_retained_artifact_snapshot",
            "original_generating_version": "NOT_ESTABLISHED",
        },
        "role_definition": {
            "source_entity": "http://www.w3.org/2004/02/skos/core#closeMatch",
            "ontology_iri": "http://www.w3.org/2004/02/skos/core",
            "extent": "full_selected_node_direct_named_constraint_nodes_and_ontology_header/v1",
            "definition_locator": {
                "property_iri": "http://www.w3.org/2004/02/skos/core#closeMatch",
                "field_iri": "http://www.w3.org/2004/02/skos/core#definition",
                "language": "en", "datatype": None, "direct_child_index": 2,
                "node_span": span(200, 300, "node"), "content_span": span(220, 280, "content"),
                "decoded_text_sha256": h("text"), "characters": 60, "utf8_bytes": 60,
            },
            "bridge": {
                "identity": "synthetic-html", "reference": "https://example.org/synthetic.html",
                "sha256": h("html"), "bytes": 2000,
                "format": "w3c_html_serialized_identifier_association",
                "version": {"kind": "html_document_metadata_only",
                            "reference": "https://example.org/synthetic-document/",
                            "date": "2009-08-18", "status": "W3C Recommendation"},
                "namespace": "skos", "original_id": "skos:closeMatch",
                "source_entity": "http://www.w3.org/2004/02/skos/core#closeMatch",
                "entry_locator": {
                    "entry_original_id": "skos:closeMatch",
                    "compact_token": span(110, 125, "token"),
                    "full_IRI": span(160, 206, "iri"),
                    "header_row": span(100, 150, "header"),
                    "URI_row": span(155, 220, "urirow"),
                    "contiguous_identity_block": span(100, 220, "block"),
                },
                "replay_sha256": h("html-replay"),
                "authority_relationship": "SAME_AUTHORITY_DIFFERENT_BYTE_REPRESENTATIONS",
                "original_generating_version": "NOT_ESTABLISHED",
            },
        },
        "replay": {"implementation_sha256": h("runtime"), "facts_sha256": h("facts"),
                   "definition_sha256": h("definition"), "context_sha256": h("context"),
                   "source_replay_sha256": h("rdf-replay"),
                   "packet_reconstruction_sha256": h("packet-reconstruction")},
        "explanation": {"author_id": "synthetic-author",
                        "authorship": "independently_authored_declared", "text_sha256": h("explanation")},
    }
    coverage = {"coverage_id": "synthetic-definition", "purpose": "definition",
                "original_field": "relation", "original_id": "skos:closeMatch",
                "semantic_role": "predicate", "axis": "relation", "dimension": "definition",
                "scope": "exact", "assertion_scope": "synthetic inspected-snapshot definition only",
                "disposition": "QUALIFIED_EXACT", "review_receipt_sha256": h("semantic")}
    reg = {"profile": candidate.PROFILE, "registration_id": "synthetic-registration",
           "status": "SCOPED_REVIEW_RECORD_NOT_NATIVE_ADMISSION", "binding": binding,
           "coverage": [coverage]}
    for field in candidate.REVIEW_FIELDS:
        reg[field] = {"status": "INDEPENDENTLY_REVIEWED", "basis": "Synthetic explicit decision",
                      "review_receipt_sha256": h(field)}
    policy = {
        "profile": candidate.POLICY_PROFILE, "policy_id": "synthetic-policy",
        "scope": "QUALIFICATION_CONTRACT_ONLY_NOT_NATIVE_ADMISSION", "protocol_id": "synthetic-protocol",
        "registrations": [],
        "replay_implementation_sha256s": [h("runtime")],
        "review_receipt_sha256s": [h(key) for key in (*candidate.REVIEW_FIELDS, "semantic", "scope")],
        "snapshot_scope_policy": {
            "claim": "INSPECTED_SNAPSHOT_ONLY_NOT_EMBEDDED_OR_ORIGINAL_RELEASE",
            "representation": "RDF_SNAPSHOT_AND_SERIALIZED_HTML_ASSOCIATION",
            "original_field": "relation", "original_id": "skos:closeMatch",
            "review_receipt_sha256": h("scope"),
        },
    }
    return reg, policy


def anchors(binding):
    # Fixture-only independent caller model. Production MUST NOT derive trust this way.
    return {
        "expected_binding_sha256": hashlib.sha256(raw(binding)).hexdigest(),
        "expected_packet_binding_sha256": hashlib.sha256(raw(binding["packet_binding"])).hexdigest(),
        "expected_source_sha256": binding["source"]["sha256"],
        "expected_bridge_sha256": binding["role_definition"]["bridge"]["sha256"],
        "expected_runtime_sha256": binding["replay"]["implementation_sha256"],
        "expected_source_replay_sha256": binding["replay"]["source_replay_sha256"],
        "expected_bridge_replay_sha256": binding["role_definition"]["bridge"]["replay_sha256"],
        "expected_packet_reconstruction_sha256": binding["replay"]["packet_reconstruction_sha256"],
        "expected_explanation_sha256": binding["explanation"]["text_sha256"],
    }


def invoke(reg, policy, *, fixed=None, amend_policy=True, **overrides):
    binding = reg["binding"]
    a = anchors(binding) if fixed is None else dict(fixed)
    r = raw(reg)
    if amend_policy:
        policy = copy.deepcopy(policy)
        policy["registrations"] = [{"registration_id": reg["registration_id"],
                                    "sha256": hashlib.sha256(r).hexdigest()}]
    a.update(expected_registration_sha256=hashlib.sha256(r).hexdigest(),
             expected_policy_sha256=hashlib.sha256(raw(policy)).hexdigest())
    a.update(overrides)
    return candidate.validate_skos_snapshot_qualification(r, raw(policy), binding=binding, **a)


def set_path(value, path, replacement):
    for key in path[:-1]:
        value = value[key]
    value[path[-1]] = replacement


class SnapshotQualificationControls(unittest.TestCase):
    def test_exact_synthetic_scope_and_same_authority(self):
        r, p = fixture()
        result = invoke(r, p)
        self.assertEqual(len(result["eligible_coverage"]), 1)
        self.assertEqual(result["authority_relationship"], "SAME_AUTHORITY_DIFFERENT_BYTE_REPRESENTATIONS")
        self.assertFalse(result["independence_inferred_from_distinct_hashes"])
        self.assertFalse(result["native_profile_admitted"])
        self.assertFalse(result["scientific_approval"])
        self.assertFalse(result["complete_source_report"])
        self.assertEqual(result["original_generating_version"], "NOT_ESTABLISHED")
        self.assertIsNone(result["embedded_ontology_release"])

    def test_no_reviews_context_only_has_no_capability(self):
        r, p = fixture()
        for key in candidate.REVIEW_FIELDS:
            r[key].update(status="UNESTABLISHED", review_receipt_sha256=None)
        r["coverage"][0].update(disposition="CONTEXT_ONLY", scope="context", review_receipt_sha256=None)
        result = invoke(r, p)
        self.assertEqual(result["eligible_coverage"], [])
        self.assertEqual(len(result["context_coverage"]), 1)

    def test_each_review_required_for_exact(self):
        for key in candidate.REVIEW_FIELDS:
            for mode in ("unestablished", "missing", "unrecognized"):
                with self.subTest(field=key, mode=mode):
                    r, p = fixture()
                    if mode == "missing":
                        del r[key]
                    elif mode == "unestablished":
                        r[key].update(status="UNESTABLISHED", review_receipt_sha256=None)
                    else:
                        r[key]["review_receipt_sha256"] = h("unrecognized")
                    with self.assertRaises(candidate.QualificationError):
                        invoke(r, p)

    def test_all_independent_anchor_mismatches_and_nulls(self):
        r, p = fixture()
        keys = tuple(anchors(r["binding"])) + (
            "expected_registration_sha256", "expected_policy_sha256")
        for key in keys:
            for wrong in (h("wrong"), None):
                with self.subTest(anchor=key, wrong=wrong is None):
                    with self.assertRaises(candidate.QualificationError):
                        invoke(r, p, **{key: wrong})

    def test_changed_binding_rejected_by_original_caller(self):
        r, p = fixture()
        a = anchors(r["binding"])
        r["binding"]["source"]["reference"] = "https://example.org/swapped"
        with self.assertRaises(candidate.QualificationError):
            invoke(r, p, fixed=a)

    def test_identity_snapshot_and_old_profile_refusals(self):
        mutations = [
            (("profile",), "kg-microbe-authority-role-witness-qualification/v1"),
            (("profile",), "kg-microbe-authority-role-union-qualification/v1"),
            (("binding", "entity"), "skos:exactMatch"),
            (("binding", "original_field"), "predicate"),
            (("binding", "packet_binding", "original_fields", "relation"), "skos:exactMatch"),
            (("binding", "source", "format"), "rdfxml_obo_relation"),
            (("binding", "source", "version", "kind"), "embedded"),
            (("binding", "source", "version", "embedded_ontology_release"), "2009-08-18"),
            (("binding", "source", "version", "value"), h("other-version")),
            (("binding", "source", "version_role"), "inspected_retained_release"),
            (("binding", "source", "original_generating_version"), "2009-08-18"),
            (("binding", "source", "retrieved_at"), "2026-01-01T00:00:00.000"),
            (("binding", "role_definition", "source_entity"), "http://example.org/wrong"),
            (("binding", "role_definition", "ontology_iri"), "http://example.org/wrong"),
            (("binding", "role_definition", "definition_locator", "field_iri"), "http://example.org/label"),
            (("binding", "role_definition", "bridge", "namespace"), "owl"),
            (("binding", "role_definition", "bridge", "version", "kind"), "embedded"),
            (("binding", "role_definition", "bridge", "version", "date"), "2009-99-99"),
            (("binding", "role_definition", "bridge", "original_generating_version"), "2009"),
            (("binding", "role_definition", "bridge", "authority_relationship"), "INDEPENDENT_AUTHORITY"),
            (("binding", "explanation", "authorship"), "copied"),
        ]
        for path, value in mutations:
            with self.subTest(path=path):
                r, p = fixture()
                set_path(r, path, value)
                with self.assertRaises(candidate.QualificationError):
                    invoke(r, p)

    def test_packet_and_distinct_representation_controls(self):
        for mode in ("missing-input", "duplicate-instance", "RDF-copy", "HTML-copy", "same-source"):
            with self.subTest(mode=mode):
                r, p = fixture()
                b = r["binding"]
                instances = b["packet_binding"]["source_instances"]
                if mode == "missing-input":
                    instances[1]["role"] = "embedded_source_text"
                elif mode == "duplicate-instance":
                    instances.append(copy.deepcopy(instances[0]))
                elif mode == "RDF-copy":
                    b["source"]["sha256"] = b["source"]["version"]["value"] = instances[0]["sha256"]
                elif mode == "HTML-copy":
                    b["role_definition"]["bridge"]["sha256"] = instances[1]["sha256"]
                else:
                    b["role_definition"]["bridge"]["sha256"] = b["source"]["sha256"]
                with self.assertRaises(candidate.QualificationError):
                    invoke(r, p)

    def test_missing_replay_and_authorship_fields(self):
        for section, key in (("replay", "source_replay_sha256"),
                             ("replay", "packet_reconstruction_sha256"),
                             ("replay", "implementation_sha256"),
                             ("replay", "definition_sha256"),
                             ("replay", "context_sha256"),
                             ("explanation", "text_sha256"),
                             ("explanation", "author_id")):
            with self.subTest(section=section, key=key):
                r, p = fixture()
                a = anchors(r["binding"])
                del r["binding"][section][key]
                with self.assertRaises(candidate.QualificationError):
                    invoke(r, p, fixed=a)

    def test_policy_scope_and_runtime_controls(self):
        for mode in ("no-scope", "unrecognized-scope-review", "unrecognized-runtime",
                     "old-policy", "forged-release-scope", "no-registration", "duplicate-registration"):
            with self.subTest(mode=mode):
                r, p = fixture()
                amend = True
                if mode == "no-scope":
                    del p["snapshot_scope_policy"]
                elif mode == "unrecognized-scope-review":
                    p["snapshot_scope_policy"]["review_receipt_sha256"] = h("unrecognized")
                elif mode == "unrecognized-runtime":
                    p["replay_implementation_sha256s"] = [h("other-runtime")]
                elif mode == "old-policy":
                    p["profile"] = "kg-microbe-authority-role-qualification-policy/v1"
                elif mode == "forged-release-scope":
                    p["snapshot_scope_policy"]["claim"] = "ORIGINAL_RELEASE"
                elif mode == "no-registration":
                    p["registrations"] = [{"registration_id": "other", "sha256": h("other")}]
                    amend = False
                else:
                    item = {"registration_id": r["registration_id"], "sha256": hashlib.sha256(raw(r)).hexdigest()}
                    p["registrations"] = [item, item]
                    amend = False
                with self.assertRaises(candidate.QualificationError):
                    invoke(r, p, amend_policy=amend)

    def test_locator_bounds(self):
        mutations = [
            (("definition_locator", "node_span", "end_byte_exclusive"), 2001),
            (("definition_locator", "node_span", "bytes"), 99),
            (("definition_locator", "content_span"), span(1, 9, "outside")),
            (("definition_locator", "characters"), 1001),
            (("bridge", "entry_locator", "compact_token"), span(1, 16, "outside")),
            (("bridge", "entry_locator", "full_IRI"), span(1, 47, "outside")),
            (("bridge", "entry_locator", "URI_row"), span(90, 230, "overlap")),
            (("bridge", "entry_locator", "contiguous_identity_block"), span(100, 200, "too-short")),
        ]
        for path, value in mutations:
            with self.subTest(path=path):
                r, p = fixture()
                set_path(r["binding"]["role_definition"], path, value)
                with self.assertRaises(candidate.QualificationError):
                    invoke(r, p)

    def test_coverage_limits_and_correspondence(self):
        for key, value in (("purpose", "identity"), ("dimension", "identity"),
                           ("axis", "subject_node"), ("semantic_role", "object"),
                           ("original_id", "skos:exactMatch"), ("scope", "context"),
                           ("review_receipt_sha256", h("unrecognized"))):
            with self.subTest(key=key):
                r, p = fixture()
                r["coverage"][0][key] = value
                with self.assertRaises(candidate.QualificationError):
                    invoke(r, p)
        r, p = fixture()
        item = r["coverage"][0]
        item.update(purpose="source_report", axis="claim")
        with self.assertRaises(candidate.QualificationError):
            invoke(r, p)
        r, p = fixture()
        item = copy.deepcopy(r["coverage"][0])
        item.update(coverage_id="report", purpose="source_report", axis="claim")
        r["coverage"].append(item)
        self.assertEqual(len(invoke(r, p)["eligible_coverage"]), 2)
        item["assertion_scope"] = "different scope"
        with self.assertRaises(candidate.QualificationError):
            invoke(r, p)
        r, p = fixture()
        r["coverage"].append(copy.deepcopy(r["coverage"][0]))
        with self.assertRaises(candidate.QualificationError):
            invoke(r, p)

    def test_unqualified_record_shapes_and_malformed_bytes(self):
        # Mirrors only unissued shape, not actual retained records or their source content.
        for value in (
            {"status": "UNREGISTERED_SNAPSHOT_REPLAY_ONLY", "qualification": None},
            {"profile": "unregistered-metadata-container", "reviews": None, "eligible_coverage": []},
            {"snapshot": {}, "association": {}, "policy": None, "runtime": None},
        ):
            with self.subTest(shape=tuple(value)):
                b = raw(value)
                with self.assertRaises(candidate.QualificationError):
                    candidate._load(b, hashlib.sha256(b).hexdigest(), "registration")
        for b in (b'{"x":1,"x":2}', b'{"x":NaN}', b"[]", b"\xff", b"x" * (candidate.base.MAX_BYTES + 1)):
            with self.subTest(raw_size=len(b)):
                with self.assertRaises(candidate.QualificationError):
                    candidate._load(b, hashlib.sha256(b).hexdigest(), "registration")

