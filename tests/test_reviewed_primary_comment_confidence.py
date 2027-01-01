"""Check Claw's exact v3 comment and confidence scope through the native CLI, MIM #1913."""

import hashlib
import json
import subprocess

import pytest
from test_mim_owned_name_export import cli as cli  # noqa: F401
from test_mim_owned_name_export import read_rows
from test_mim_stable_identity import stable_cli as stable_cli  # noqa: F401
from test_reviewed_primary_methods import (
    API,
    SCOPED_FIXTURE,
    commit_controls,
    scoped_controls,
    setup,
)


def stage(stable_cli, *, change=None):
    doc, index, original = setup(stable_cli)
    scope = API.COMMENT_WITHOUT_CONFIDENCE
    scoped_controls(doc, index, scope)
    doc["schema_version"] = 3
    before = doc["before"]
    assert before["comment"] == "" and before["confidence"]
    reviewed = {**before, "comment": "Only the family is specified.", "confidence": ""}
    doc["reviewed"] = reviewed
    proposal = {
        "subject_id": doc["subject"],
        "prospective_edit_fields_from_generation": ["comment", "confidence"],
        "historical_replacement_sha256": doc["sha256"], "proposed_row": dict(reviewed),
        "proposed_row_sha256": API._row_digest(reviewed),
    }
    if change == "v2":
        doc["schema_version"] = 2
    elif change == "scope":
        doc["entries"][0]["correction_scope"] = API.COMMENT_SCOPE
    elif change == "proposal-scope":
        proposal["correction_scope"] = "mapping_method"
    elif change == "explicit-scope":
        proposal["correction_scope"] = scope
    elif change == "order":
        proposal["prospective_edit_fields_from_generation"].reverse()
    elif change == "missing-field":
        proposal["prospective_edit_fields_from_generation"].pop()
    elif change == "different-before":
        proposal["historical_replacement_sha256"] = "a" * 64
    elif change == "signed-subject":
        proposal["subject_id"] = "MIM:0000999"
    elif change == "different-after":
        proposal["proposed_row"]["other"] = "a different alias"
        proposal["proposed_row_sha256"] = API._row_digest(proposal["proposed_row"])
    elif change == "different-after-digest":
        proposal["proposed_row_sha256"] = "b" * 64

    root = stable_cli["root"]
    relative = "reports/combined-proposal.json"
    path = root / relative
    path.parent.mkdir(exist_ok=True)
    raw = json.dumps(proposal).encode()
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    doc["entries"][0]["proposal"] = {"path": relative, "sha256": "0" * 64 if change == "digest" else digest}
    (root / API.CONTRACT).write_bytes(SCOPED_FIXTURE + b"""
old_inputs = required_inputs
def required_inputs(raw):
    return old_inputs(raw) | {"reports/combined-proposal.json"}
""")
    index.write_text(json.dumps(doc))
    subprocess.run(["git", "-C", str(root), "add", "--", relative], check=True)
    commit_controls(root)
    return doc, original


@pytest.mark.parametrize("explicit_scope", [None, "explicit-scope"])
def test_stable_cli_emits_only_two_selected_fields_and_preserves_the_sibling(stable_cli, explicit_scope):
    doc, original = stage(stable_cli, change=explicit_scope)
    output, _, manifest = stable_cli["run"]()
    physical = read_rows(output.read_bytes())
    assert physical == [doc["reviewed"], read_rows(original)[1]]
    proof = json.loads(manifest.read_bytes())["reviewed_primary_methods"][doc["subject"]]
    assert proof == {"owner_path": doc["owner"], "generated_sha256": doc["sha256"],
                     "correction_scope": API.COMMENT_WITHOUT_CONFIDENCE, "reviewed_row": physical[0]}
    marker = next(row for row in output.read_bytes().splitlines() if row.startswith(API.MARKER.encode()))
    API.verify_marked_rows(output.read_bytes(), marker)


@pytest.mark.parametrize("change,message", [
    ("v2", "scope roster"), ("scope", "scope, owner or preimage"),
    ("proposal-scope", "Signed field list"),
    ("order", "Signed field list"), ("missing-field", "Signed field list"),
    ("different-before", "Signed field list"), ("signed-subject", "Signed field list"),
    ("different-after", "Signed field list"),
    ("different-after-digest", "Signed field list"), ("digest", "Changed signed"),
])
def test_changed_v3_selection_keeps_old_output(stable_cli, change, message):
    _, old = stage(stable_cli, change=change)
    with pytest.raises(ValueError, match=message):
        stable_cli["run"]()
    assert stable_cli["output"].read_bytes() == old


def test_v3_requires_removing_a_real_score_and_adding_just_one_line():
    original = {**dict.fromkeys(API.NATIVE_COLUMNS, ""), "subject_id": "MIM:0000001", "confidence": "0.9"}
    revised = {**original, "confidence": "", "comment": "Reviewed chemical caveat."}
    scope = API.COMMENT_WITHOUT_CONFIDENCE
    API.verify_field_change(scope, original, revised)
    with pytest.raises(ValueError, match="identical row fields"):
        API.verify_field_change(scope, original, {**revised, "unexpected": "extra"})
    for field in set(original) - {"comment", "confidence"}:
        with pytest.raises(ValueError, match="removal of a numeric confidence"):
            API.verify_field_change(scope, original, {**revised, field: "different"})
    for score in ("", "missing", "Infinity", "NaN", "-0.1", "1.01"):
        with pytest.raises(ValueError, match="removal of a numeric confidence"):
            API.verify_field_change(scope, {**original, "confidence": score}, revised)
    for comment in ("", " ", "one\ntwo", "one\ttwo", "one\rtwo"):
        with pytest.raises(ValueError, match="removal of a numeric confidence"):
            API.verify_field_change(scope, original, {**revised, "comment": comment})
    with pytest.raises(ValueError, match="removal of a numeric confidence"):
        API.verify_field_change(scope, {**original, "comment": "Previously retained wording."}, revised)
    for score in ("0.9", "0.8", " "):
        with pytest.raises(ValueError, match="removal of a numeric confidence"):
            API.verify_field_change(scope, original, {**revised, "confidence": score})
