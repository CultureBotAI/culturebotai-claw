"""Verify the governed-only ScaleupMech registration across the fleet interfaces (#1254)."""

from pathlib import Path

import pytest
import yaml

from kg_microbe_config import default_config_path
from kg_microbe_embeddings.rollout import load_rollout
from kg_microbe_fleet import load_fleet_manifest
from kg_microbe_governance import load_governance_manifest
from kg_microbe_governance.infrastructure_admission import NATIVE_TESTS
from kg_microbe_merge_queue import load_policy
from plugins.repository_settings import RepositoryConfigurationError, RepositorySettings

KEY = "scaleupmech"
REPOSITORY = "CultureBotAI/ScaleupMech"


def test_one_public_identity_with_only_governed_file_sync():
    fleet = load_fleet_manifest()
    mech = fleet.get(KEY)
    assert mech.github == REPOSITORY
    assert mech.package_path == "src/scaleupmech"
    assert mech.environment_variable == "SCALEUPMECH_ROOT"
    assert mech.schema_paths == ("src/scaleupmech/schema/scaleupmech.yaml",)
    assert mech.record_globs == ("data/scale_transfers/*.yaml",)
    assert not mech.serialization.verified and not mech.serialization.options
    assert {k for k, v in mech.capabilities.items() if v.is_enabled} == {"vendored_sync"}
    assert sum(m.github == REPOSITORY for m in fleet.public().mechs.values()) == 1
    manifest = load_governance_manifest()
    member = manifest.consumer_for(KEY)
    assert member.package_path == mech.package_path and member.github == REPOSITORY
    rows = manifest.artifacts_for(member)
    assert len(rows) == 22
    assert {a.artifact_id for a in rows if a.consumers} == NATIVE_TESTS


def test_scope_and_runtime_registration():
    config = yaml.safe_load(default_config_path().read_text())
    assert config["repositories"][KEY]["path"] == "${SCALEUPMECH_ROOT}"
    settings = RepositorySettings.from_environment(environ={})
    with pytest.raises(RepositoryConfigurationError, match="SCALEUPMECH_ROOT"):
        settings.get_target(KEY)
    assert load_policy()[KEY] == {".github/workflows/validate-strict.yaml": ["validate-strict"]}
    assert load_rollout()["mechs"][KEY]["native"] == "no_pipeline_in_audited_source"


def test_inventory_matches_nonrecursive_scale_transfer_glob(tmp_path: Path):
    records = tmp_path / "data/scale_transfers"
    (records / "notes").mkdir(parents=True)
    for name in ("transfer.yaml", "notes/draft.yaml", "other.json"):
        (records / name).touch()
    paths = load_fleet_manifest().get(KEY).record_globs
    assert {p for pattern in paths for p in tmp_path.glob(pattern)} == {records / "transfer.yaml"}
