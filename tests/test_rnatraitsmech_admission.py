"""RNATraitsMech joins the fleet for governed files only (#1520)."""

import json
from pathlib import Path

import pytest
import yaml

from kg_microbe_config import default_config_path
from kg_microbe_embeddings.rollout import load_rollout
from kg_microbe_fleet import load_fleet_manifest
from kg_microbe_governance import load_governance_manifest
from kg_microbe_governance.candidates import load_candidates
from kg_microbe_governance.infrastructure_admission import ADMITTED_CAPABILITIES, canonical_sha
from kg_microbe_merge_queue import load_policy
from plugins.repository_settings import RepositoryConfigurationError, RepositorySettings

ROOT = Path(__file__).resolve().parents[1]
KEY = "rnatraitsmech"
DECLARATION = ROOT / "src/kg_microbe_governance/releases/rnatraitsmech-infrastructure-admission-v1.json"


def test_rna_identity_is_consistent_across_runtime_surfaces():
    mech = load_fleet_manifest().get(KEY)
    assert mech.github == "CultureBotAI/RNATraitsMech"
    assert mech.environment_variable == "RNATRAITSMECH_ROOT"
    assert mech.package_path == "src/rnatraitsmech"
    assert mech.schema_paths == ("src/rnatraitsmech/schema/rnatraitsmech.yaml",)
    consumer = load_governance_manifest().consumer_for(KEY)
    assert (consumer.github, consumer.package_path) == (mech.github, mech.package_path)
    config = yaml.safe_load(default_config_path().read_text())
    assert config["repositories"][KEY]["path"] == "${RNATRAITSMECH_ROOT}"
    assert "RNATRAITSMECH_ROOT=/absolute/path/to/RNATraitsMech" in (ROOT / ".env.example").read_text()
    research = yaml.safe_load((ROOT / "src/kg_microbe_research/schema/research.yaml").read_text())
    assert "RNATraitsMech" in research["enums"]["MechEnum"]["permissible_values"]


def test_a_member_is_no_longer_a_candidate():
    assert KEY not in load_candidates()
    with pytest.raises(RepositoryConfigurationError):
        RepositorySettings.get_candidate_target(KEY, environ={"RNATRAITSMECH_ROOT": "/nonexistent"})


def test_admission_enables_only_the_governed_files():
    mech = load_fleet_manifest().get(KEY)
    assert {key for key, cap in mech.capabilities.items() if cap.is_enabled} == {"vendored_sync"}
    assert not mech.serialization.verified
    assert not mech.serialization.options
    # The corpus describes molecules, so it proposes no microbial phenotype terms.
    assert mech.capabilities["metpo_proposal"].status == "not_applicable"
    assert load_rollout()["mechs"][KEY]["native"] == "no_pipeline_in_audited_source"


def test_queue_policy_names_the_native_required_jobs():
    assert load_policy()[KEY] == {
        ".github/workflows/qc.yaml": ["qc"],
        ".github/workflows/vendored-sync.yaml": ["vendored-sync"],
    }


def test_rna_inventory_follows_the_native_recursive_yaml_reader(tmp_path):
    """#1516: records at the root and in subdirectories both count."""
    records = tmp_path / "data/traits"
    (records / "motifs").mkdir(parents=True)
    (records / "root.yaml").touch()
    (records / "motifs/nested.yaml").touch()
    (records / "motifs/notes.txt").touch()
    (tmp_path / "data/fixture.yaml").touch()

    globs = load_fleet_manifest().get(KEY).record_globs
    found = {path for pattern in globs for path in tmp_path.glob(pattern)}
    assert found == set(records.rglob("*.yaml"))


def test_the_member_is_visible_without_a_configured_root():
    settings = RepositorySettings.from_environment(environ={})
    assert KEY in settings.unconfigured
    with pytest.raises(RepositoryConfigurationError, match="RNATRAITSMECH_ROOT"):
        settings.get_target(KEY)


def test_a_capability_added_to_the_catalogue_later_keeps_the_sealed_entry_valid():
    """The gate falls back to the entry limited to ADMITTED_CAPABILITIES, so seal that form."""
    fleet = yaml.safe_load((ROOT / "src/kg_microbe_fleet/fleet.yaml").read_text())
    entry = fleet["mechs"][KEY]
    limited = {name: value for name, value in entry["capabilities"].items() if name in ADMITTED_CAPABILITIES}
    assert set(limited) == ADMITTED_CAPABILITIES
    sealed = json.loads(DECLARATION.read_text())["fleet_entry_sha256"]
    assert sealed == canonical_sha({**entry, "capabilities": limited})
