"""CLAW #1254. Test retained installation evidence separately from active authority."""
import hashlib
import json
import runpy
from pathlib import Path

import pytest
import yaml

from kg_microbe_fleet import load_fleet_manifest

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "docs/reviews/2026-12-28-scaleup-admission"
FLEET = ROOT / "src/kg_microbe_fleet/fleet.yaml"
verify = runpy.run_path(str(ROOT / "scripts/adhoc/verify_scaleup_transition_20261228.py"))["check_retained"]


@pytest.fixture
def evidence():
    return json.loads((REVIEW / "evidence.json").read_text())


def test_retained_footprint_and_proposed_changes(evidence):
    verify(evidence)
    # Freeze the full online comparison, including the newer proposed files.
    # CI need not fetch either historical commit or compare against moving main.
    assert hashlib.sha256((REVIEW / "evidence.json").read_bytes()).hexdigest() == (
        "44600447c22befe11c5af28be6eb611cae10adbf1572eaefb67f61edefecd977"
    )
    assert evidence["public"] is True
    assert evidence["tracked_records"] == []
    files = evidence["files"]
    assert len(files) == 22
    changed = set()
    for row in files:
        different = (row["installed_sha256"], row["mode"]) != (row["proposed_sha256"], row["proposed_mode"])
        assert row["requires_update"] is different
        if different:
            changed.add(row["id"])
    assert changed == {"merge_queue_admission_controller", "shared_mech_schema",
                       "vendored_checker", "backlog_loop_contract"}


@pytest.mark.parametrize("field", [
    "repository", "repository_id", "installed_pin", "installed_manifest_sha256",
    "native_revision", "tree", "comparison_revision",
])
def test_wrong_identity_or_source_refused(evidence, field):
    evidence[field] = "other"
    with pytest.raises(ValueError):
        verify(evidence)


@pytest.mark.parametrize("change", ["missing", "duplicate", "id", "path", "installed_sha256", "mode"])
def test_incomplete_or_changed_install_refused(evidence, change):
    files = evidence["files"]
    if change == "missing":
        files.pop()
    elif change == "duplicate":
        files[-1] = files[0]
    else:
        files[0][change] = "changed"
    with pytest.raises(ValueError):
        verify(evidence)


def test_candidate_projects_once_and_only_enables_file_checks(tmp_path, evidence):
    draft = yaml.safe_load((REVIEW / "candidate.yaml").read_text())
    assert draft["authority"] == "review_only" and draft["admission_holds"]
    assert draft["evidence_revision"] == evidence["native_revision"]
    assert draft["manifest_key"] == "scaleupmech"
    assert draft["public_projection_tags"] == []
    entry = draft["manifest_entry"]
    assert entry["github"] == evidence["repository"]
    assert not entry.get("tags")
    assert not entry["serialization"]["verified"]
    assert entry["record_globs"] == ["data/scale_transfers/*.yaml"]
    source = yaml.safe_load(FLEET.read_text())
    source["mechs"]["scaleupmech"] = entry
    path = tmp_path / "fleet.yaml"
    path.write_text(yaml.safe_dump(source, sort_keys=False))
    fleet = load_fleet_manifest(path)
    for manifest in (fleet, fleet.public()):
        target = manifest.get("scaleupmech")
        assert sum(m.github == entry["github"] for m in manifest.mechs.values()) == 1
        assert {k for k, cap in target.capabilities.items() if cap.is_enabled} == {"vendored_sync"}
