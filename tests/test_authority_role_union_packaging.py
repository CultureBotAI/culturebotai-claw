"""Shared resource packaging and maintained inventory regressions.
2026-12-02, issues 220/228/267. Synthetic package/metadata checks only: no Edge
parser replay, real authority bodies, registration, native profile or admission.
"""
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from kg_microbe_governance.artifacts.scripts import (
    authority_role_union_witness_qualification as union,
)
from kg_microbe_governance.artifacts.scripts import authority_role_witness_qualification as legacy
from kg_microbe_skills import template

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/kg_microbe_governance"
RESOURCE_PINS = {
    "artifacts/scripts/authority_role_union_witness_qualification.py":
        "b39b646503b3b54274e659231a9b0344b64fd86196ce0d3d07d4757e9670b6dc",
    "artifacts/schema/authority_role_union_witness_qualification.yaml":
        "edcb3bbd616ef9e8d8af4a730c3e940b39c41312c164b9e2bcf18ea33dfdfca5",
}
PRESTART_PINS = {
    "artifacts/scripts/current_ledger_prestart.py":
        "ca51f43775317677d9346487447b705aaf4b9c969fd5ae994ef8ac9a32e5a299",
    "artifacts/schema/current_ledger_prestart.json":
        "343db8b93a3cc5ae21915c2c4e7c76327fe2f0252068b309fd52e622bcc52fe9",
}
LEGACY_PINS = {
    "artifacts/scripts/authority_role_witness_qualification.py":
        "7c926714e78da645e5bfd303c9f744369f678e430a0f1975a8abec0bd9cc3110",
    "artifacts/schema/authority_role_witness_qualification.yaml":
        "60f9cdc27f0507617343bad41b6cdec9c17db9f0870798c6ec588f3c2e1cef72",
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def test_real_shared_imports_and_resource_identity():
    assert Path(union.__file__).resolve() == PACKAGE / next(iter(RESOURCE_PINS))
    assert Path(legacy.__file__).resolve() == PACKAGE / next(iter(LEGACY_PINS))
    for name, expected in {**RESOURCE_PINS, **LEGACY_PINS}.items():
        assert digest((PACKAGE / name).read_bytes()) == expected
    schema = json.loads((PACKAGE / "artifacts/schema/authority_role_union_witness_qualification.yaml").read_bytes())
    assert union.SCHEMA == schema
    Draft202012Validator.check_schema(schema)
    assert union.PROFILE != legacy.PROFILE
    assert union.POLICY_PROFILE != legacy.POLICY_PROFILE


def test_maintained_inventory_detects_exact_four_added_authorities():
    actual = template.source_inventory(ROOT)
    original = json.loads((ROOT / template.BASELINE_PATH).read_bytes())["sources"]
    added = {"src/kg_microbe_governance/" + name: value
             for name, value in {**RESOURCE_PINS, **PRESTART_PINS}.items()}
    old = {name: value for name, value in original.items() if name not in added}
    assert len(old) == 69
    assert actual == {**old, **added}
    assert len(actual) == 73


def test_maintained_cli_refuses_stale_baseline_without_writing(tmp_path):
    # A synthetic incomplete baseline exercises the actual installed CLI.
    # Its two missing entries are intentional; no baseline is hand-repaired.
    fixture = tmp_path / "stale-baseline-source"
    fixture.mkdir()
    actual = template.source_inventory(ROOT)
    for name in actual:
        path = fixture / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / name).read_bytes())
    baseline = json.loads((ROOT / template.BASELINE_PATH).read_bytes())
    for name in RESOURCE_PINS:
        baseline["sources"].pop("src/kg_microbe_governance/" + name, None)
    path = fixture / template.BASELINE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(baseline) + "\n")
    before = path.read_bytes()
    result = subprocess.run(
        [sys.executable, "-B", "-m", "kg_microbe_skills.template_cli",
         "check-baseline", "--source-root", str(fixture)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 1
    error = json.loads(result.stderr)["error"]
    assert error.startswith("canonical baseline drift: ")
    assert set(error.split(": ", 1)[1].split(", ")) == {
        "src/kg_microbe_governance/" + name for name in RESOURCE_PINS
    }
    assert result.stdout == ""
    assert path.read_bytes() == before


@pytest.mark.parametrize("omit_schema", [False, True])
def test_zip_resource_loader_needs_real_union_schema(tmp_path, omit_schema):
    # This is a zip-import fixture, not a wheel build or installation.
    target = tmp_path / "shared-resource-fixture.zip"
    schema_name = "artifacts/schema/authority_role_union_witness_qualification.yaml"
    with zipfile.ZipFile(target, "x") as archive:
        for path in sorted(PACKAGE.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            relative = path.relative_to(PACKAGE).as_posix()
            if omit_schema and relative == schema_name:
                continue
            archive.writestr("kg_microbe_governance/" + relative, path.read_bytes())
    code = (
        "import json; "
        "from kg_microbe_governance.artifacts.scripts import "
        "authority_role_union_witness_qualification as m; "
        "print(json.dumps({'origin':m.__file__,'schema_id':m.SCHEMA['$id']}))"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(target)
    result = subprocess.run(
        [sys.executable, "-B", "-c", code], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=30, check=False,
    )
    if omit_schema:
        assert result.returncode != 0
        assert "FileNotFoundError" in result.stderr
        assert schema_name in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        value = json.loads(result.stdout)
        assert value["origin"].startswith(str(target) + "/kg_microbe_governance/")
        assert value["schema_id"] == union.SCHEMA["$id"]

