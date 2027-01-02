"""Safety tests for the experimental unified ingredient pipeline."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml
from git import Repo

from pipelines.unified_ingredient_mapping_pipeline import (
    ApplyModeUnavailableError,
    UnifiedIngredientMappingPipeline,
)
from plugins.repository_settings import (
    RepositoryConfigurationError,
    RepositorySettings,
)


def _repository(path, identity):
    repo = Repo.init(path, mkdir=True)
    repo.create_remote("origin", f"https://github.com/{identity}.git")
    return repo


def test_apply_mode_is_rejected_before_pipeline_side_effects():
    pipeline = object.__new__(UnifiedIngredientMappingPipeline)
    pipeline._revalidate_repository_targets = Mock()

    with pytest.raises(ApplyModeUnavailableError, match="not yet atomic"):
        pipeline.run(dry_run=False)

    pipeline._revalidate_repository_targets.assert_called_once_with()


def test_repository_identity_is_revalidated_at_run_time(tmp_path):
    culturemech = _repository(tmp_path / "culturemech", "CultureBotAI/CultureMech")
    mim = _repository(
        tmp_path / "mediaingredientmech", "CultureBotAI/MediaIngredientMech"
    )
    settings = RepositorySettings.from_environment(
        {
            "repositories": {
                "culturemech": {"path": culturemech.working_tree_dir},
                "mediaingredientmech": {"path": mim.working_tree_dir},
            }
        },
        environ={},
    )
    pipeline = object.__new__(UnifiedIngredientMappingPipeline)
    pipeline.repository_settings = settings
    pipeline.synchronizer = SimpleNamespace(repository_settings=settings)

    culturemech.remote("origin").set_url(
        "https://github.com/CultureBotAI/culturebotai-claw.git"
    )

    with pytest.raises(RepositoryConfigurationError, match="origin identity mismatch"):
        pipeline.run(dry_run=True)


def _extract(tmp_path, export, *, invalid=False):
    pipeline = object.__new__(UnifiedIngredientMappingPipeline)
    pipeline.culturemech_root = tmp_path / "culture"
    pipeline.mim_root = tmp_path / "ingredients"
    culture = pipeline.culturemech_root / "output" / "unmapped_ingredients.yaml"
    mim = pipeline.mim_root / "data" / "curated" / "unmapped_ingredients.yaml"
    for path, payload in [(culture, export), (mim, {"ingredients": [{"id": "other"}]})]:
        path.parent.mkdir(parents=True)
        path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    report = {"steps": {}, "errors": []}
    actual, other = pipeline._step2_extract_unmapped(report)
    if invalid:
        assert "unmapped_ingredients" in report["errors"][0]
        assert "step2_extract_unmapped" not in report["steps"]
        return actual
    assert not report["errors"]
    assert other == [{"id": "other"}]
    assert report["steps"]["step2_extract_unmapped"]["culturemech_count"] == len(actual)
    return actual


def test_extract_preserves_all_six_exported_stock_groups(tmp_path):
    # Occurrence coordinates from CultureMech 83ad03f8b73b. Keep the exporter’s
    # grouping and nested paths intact without needing its checkout in CI.
    coordinates = [
        [(i, "solutions/0/composition", 2) for i in (163, 164, 165, 166)],
        [(199, "solutions/5/composition", 0), (201, "solutions/0/composition", 0)],
        [(214, "solutions/1/composition", 4)],
        [(214, "solutions/0/composition", 1)],
        [(295, "solutions/0/solutions/0/composition", 13)],
        [(511, "solutions/0/composition", 0)],
    ]
    groups = [
        {
            "occurrence_count": len(group),
            "recipe_occurrences": [
                {"recipe_id": f"CultureMech:{i:06}", "component_field": field, "component_index": n}
                for i, field, n in group
            ],
        }
        for group in coordinates
    ]
    actual = _extract(tmp_path, {"unmapped_ingredients": groups})
    assert actual == groups
    assert sum(group["occurrence_count"] for group in actual) == 10


@pytest.mark.parametrize("current", [[], [{"preferred_term": "current"}]])
def test_current_export_takes_precedence_even_when_empty(tmp_path, current):
    assert _extract(tmp_path, {
        "unmapped_ingredients": current, "ingredients": [{"preferred_term": "old"}],
    }) == current


def test_legacy_export_still_reads_ingredients(tmp_path):
    legacy = [{"preferred_term": "old"}]
    assert _extract(tmp_path, {"ingredients": legacy}) == legacy


@pytest.mark.parametrize("malformed", [None, {}, "text", ["bad row"]])
def test_malformed_current_export_cannot_silently_select_legacy(tmp_path, malformed):
    payload = {"unmapped_ingredients": malformed, "ingredients": [{"preferred_term": "old"}]}
    assert _extract(tmp_path, payload, invalid=True) == []
