"""Stable Claw primary-row generation and audit/stamping boundaries, MIM #1856."""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_mim_additional_mappings import install
from test_mim_owned_name_export import builder, read_rows
from test_mim_owned_name_export import cli as cli  # noqa: F401
from test_mim_stable_identity import stable_cli as stable_cli  # noqa: F401

API = builder._PRIMARY_METHODS
# Interface fixture. The separate real-data canary calls the actual MIM parser and both votes.
FIXTURE = b"""import json
from types import SimpleNamespace

def required_inputs(raw):
    return {json.loads(raw)["owner"]}

def load_reviewed(raw, captured, *, parse_review_bundle):
    doc = json.loads(raw)
    assert parse_review_bundle.__name__ == "parse_review_bundle"
    assert captured[doc["owner"]]
    return {doc["subject"]: SimpleNamespace(owner_path=doc["owner"], generated_sha256=doc["sha256"],
            reviewed_row=doc["reviewed"], before=doc["before"])}

def apply_reviewed(entry, row, path):
    if row != entry.before:
        raise ValueError("reviewed preimage differs")
    return dict(entry.reviewed_row)
"""


def commit_controls(root):
    subprocess.run(["git", "-C", str(root), "add", "-A", "--", API.INDEX, API.CONTRACT], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c",
                    "user.email=fixture@example.invalid", "commit", "-qm", "Select fixture controls"], check=True)


def setup(stable_cli):
    _, owner = install(stable_cli)
    output, _, old_manifest = stable_cli["run"]()
    before_raw = output.read_bytes()
    rows = read_rows(before_raw)
    primary = next(r for r in rows if r["object_id"] == "CHEBI:1")
    root = stable_cli["root"]
    path = root / API.INDEX
    doc = {"owner": owner.relative_to(root).as_posix(), "subject": primary["subject_id"],
           "before": primary, "sha256": hashlib.sha256(json.dumps(
               primary, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
           "reviewed": {**primary, "confidence": "", "mapping_justification": "semapv:CompositeMatching"}}
    initial = json.loads(old_manifest.read_bytes())
    assert {e["path"] for e in initial["source_inputs"] if e["sha256"] is None} >= {
        str(root / API.CONTRACT), str(path)}
    assert initial["reviewed_primary_methods"] == {}
    path.write_text(json.dumps(doc))
    (root / API.CONTRACT).write_bytes(FIXTURE)
    commit_controls(root)
    return doc, path, before_raw


def test_stable_cli_corrects_one_primary_and_preserves_independent_assertion(stable_cli):
    doc, index, before = setup(stable_cli)
    output, _, meta = stable_cli["run"]()
    old, new = read_rows(before), read_rows(output.read_bytes())
    assert len(old) == len(new) == 2
    assert [r for r in old if r["object_id"] != "CHEBI:1"] == [r for r in new if r["object_id"] != "CHEBI:1"]
    assert doc["reviewed"] in new
    manifest = json.loads(meta.read_bytes())
    assert manifest["reviewed_primary_methods"][doc["subject"]]["reviewed_row"] == doc["reviewed"]
    protected = {item["path"]: item["sha256"] for item in manifest["source_inputs"]}
    assert protected[str(index)] == hashlib.sha256(index.read_bytes()).hexdigest()
    assert str(builder.REPO_ROOT / "src/kg_microbe_governance/artifacts/scripts/record_review.py") in manifest["producer_import_snapshot"]
    assert str(builder.REPO_ROOT / "uv.lock") in manifest["producer_import_snapshot"]


@pytest.mark.parametrize("change,match", [
    ("foreign-field", "two fields"), ("unselected", "missing"), ("sibling", "preimage"),
    ("dependency", "Missing reviewed"), ("path", "input path"), ("no-module", "native MIM contract")
])
def test_invalid_native_input_does_not_replace_existing_artifacts(stable_cli, change, match):
    doc, path, raw = setup(stable_cli)
    if change == "foreign-field":
        doc["reviewed"]["comment"] = "changed"
    elif change == "unselected":
        doc["subject"] = "MIM:0009876"
    elif change == "sibling":
        doc["before"] = next(r for r in read_rows(raw) if r["object_id"] != "CHEBI:1")
    elif change == "dependency":
        doc["owner"] += ".missing"
    elif change == "path":
        doc["owner"] = "../outside"
    else:
        (stable_cli["root"] / API.CONTRACT).unlink()
    path.write_text(json.dumps(doc))
    commit_controls(stable_cli["root"])
    with pytest.raises(ValueError, match=match):
        stable_cli["run"]()
    assert stable_cli["output"].read_bytes() == raw


@pytest.mark.parametrize("change", ["substitute-reader", "remove-index", "replace-index"])
def test_fixed_controls_match_selected_git_before_execution(stable_cli, change):
    _, index, before = setup(stable_cli)
    if change == "substitute-reader":
        (stable_cli["root"] / API.CONTRACT).write_text("raise AssertionError('unchecked code ran')")
    elif change == "remove-index":
        index.unlink()
    else:
        index.write_text("{}")
    with pytest.raises(ValueError, match="differs from the selected MIM commit"):
        stable_cli["run"]()
    assert stable_cli["output"].read_bytes() == before


def test_guard_reopens_serialized_row_and_detects_late_mutation(stable_cli, monkeypatch):
    _, _, before = setup(stable_cli)
    original = builder._write_sssom

    def drift(rows, *args, **kw):
        rows[0]["validation_method"] = "later stamp"
        return original(rows, *args, **kw)

    monkeypatch.setattr(builder, "_write_sssom", drift)
    with pytest.raises(ValueError, match="Reviewed primary row conflicts"):
        stable_cli["run"]()
    assert stable_cli["output"].read_bytes() == before


def test_standalone_audit_cannot_overwrite_or_exempt_a_reviewed_row(stable_cli):
    setup(stable_cli)
    output, _, _ = stable_cli["run"]()
    spec = importlib.util.spec_from_file_location("synonym_audit", Path(builder.__file__).with_name("review_sssom_synonyms.py"))
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    raw = output.read_bytes()
    fields, rows, header = audit._load_sssom(output)
    primary = next(row for row in rows if row["object_id"] == "CHEBI:1")
    primary["validation_method"] = "none|UNKNOWN_TERM|2026-12-09"
    with pytest.raises(ValueError, match="Reviewed primary row conflicts"):
        audit._write_sssom_inplace(output, fields, rows, header)
    assert output.read_bytes() == raw


@pytest.mark.parametrize("script", ["review_sssom_synonyms.py", "merge_sssom_shard_reviews.py"])
@pytest.mark.parametrize("alias", ["same", "symlink", "hardlink", "reports"])
def test_audits_refuse_output_aliases_before_writing(tmp_path, monkeypatch, script, alias):
    spec = importlib.util.spec_from_file_location("audit_cli", Path(builder.__file__).with_name(script))
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    source = tmp_path / "candidate.tsv"
    source.write_bytes(b"original")
    report = tmp_path / "report.tsv"
    markdown = tmp_path / "report.md"
    if alias == "same":
        report = source
    elif alias == "symlink":
        markdown.symlink_to(source)
    elif alias == "hardlink":
        os.link(source, report)
    else:
        markdown = report
    monkeypatch.setattr(sys, "argv", [script, "--input", str(source), "--tsv-out", str(report),
                                      "--md-out", str(markdown)])
    with pytest.raises(ValueError, match="distinct"):
        audit.main()
    assert source.read_bytes() == b"original"

