"""Claw #1389: verify physical input copies, original stamp precedence and complete source guards."""

import hashlib
import inspect
import json
from pathlib import Path

import pytest
from test_mim_owned_name_export import builder, read_rows
from test_mim_owned_name_export import cli as cli
from test_mim_stable_identity import stable_cli as stable_cli


@pytest.mark.parametrize("mode", ["legacy", "stable"])
@pytest.mark.parametrize("kg_present", [False, True])
def test_only_path_consumers_are_staged(request, mode, kg_present, tmp_path, monkeypatch):
    fixture = request.getfixturevalue("stable_cli" if mode == "stable" else "cli")
    kg = fixture["kgm"]
    if not kg_present:
        kg.unlink()
    canonical = fixture["canonical"]
    prior = tmp_path / "explicit-prior.tsv"
    prior.write_bytes(canonical.read_bytes().replace(b"prior-reviewed-stamp", b"explicit-stamp"))
    missing = tmp_path / "missing-prior.tsv"
    empty = tmp_path / "empty-prior.tsv"
    empty.touch()
    expected = {kg} if kg_present else set()
    if mode == "legacy":
        expected.update({canonical, prior, empty})

    native = builder._build_candidate

    def inspect_physical_copies(*args, **kwargs):
        call = inspect.signature(native).bind(*args, **kwargs).arguments
        frozen = call["frozen_paths"]
        assert set(frozen) == expected
        assert set(call["stage"].glob("input-*")) == set(frozen.values())
        for source, copy in frozen.items():
            assert copy != source and copy.read_bytes() == call["snapshot"][source]
        assert call["snapshot"][missing] is None
        assert all(owner in call["snapshot"] for owner in fixture["records"].glob("*.yaml"))
        return native(*args, **kwargs)

    monkeypatch.setattr(builder, "_build_candidate", inspect_physical_copies)
    output, _, manifest_path = fixture["run"](
        "--prior-stamps-from",
        str(canonical),
        "--prior-stamps-from",
        str(missing),
        "--prior-stamps-from",
        str(prior),
        "--prior-stamps-from",
        str(empty),
    )
    manifest = json.loads(manifest_path.read_bytes())
    sources = {Path(item["path"]): item["sha256"] for item in manifest["source_inputs"]}
    assert sources[missing] is None
    assert sources[kg] == (hashlib.sha256(kg.read_bytes()).hexdigest() if kg_present else None)
    for path in [prior, empty, canonical, *fixture["records"].glob("*.yaml")]:
        assert sources[path] == hashlib.sha256(path.read_bytes()).hexdigest()
    stamps = {row["validation_method"] for row in read_rows(output.read_bytes())}
    assert stamps == ({"explicit-stamp"} if mode == "legacy" else {""})
