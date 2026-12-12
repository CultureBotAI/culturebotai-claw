"""Installed-wheel smoke for canonical fleet and governance package data."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

from test_record_review import review as review  # noqa: F401

from kg_microbe_fleet import load_fleet_manifest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def test_wheel_packages_canonical_manifests_and_payloads(tmp_path: Path, review) -> None:
    """Installed CLIs must start without a source checkout or override."""

    uv = shutil.which("uv")
    assert uv is not None, "the project test runner requires uv"
    sdist_directory = tmp_path / "sdist"
    wheel_directory = tmp_path / "wheel"
    build_environment = os.environ.copy()
    build_environment.update(
        {
            "PYTHONDONTWRITEBYTECODE": "1",
            "UV_OFFLINE": "1",
            "UV_CACHE_DIR": str(tmp_path / "uv-cache"),
        }
    )
    build_environment.pop("KG_MICROBE_FLEET_MANIFEST", None)
    source_built = subprocess.run(
        [
            uv,
            "build",
            "--sdist",
            "--no-build-isolation",
            "--out-dir",
            str(sdist_directory),
        ],
        cwd=REPOSITORY_ROOT,
        env=build_environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert source_built.returncode == 0, source_built.stdout + source_built.stderr
    source_archives = list(sdist_directory.glob("*.tar.gz"))
    assert len(source_archives) == 1
    with tarfile.open(source_archives[0], "r:gz") as source_archive:
        source_names = {name.split("/", 1)[1] for name in source_archive.getnames() if "/" in name}
    assert "src/kg_microbe_fleet/fleet.yaml" in source_names
    facet_assets = (
        "kg_microbe_browser/facets.py",
        "kg_microbe_browser/assets/record-facets.js",
        "kg_microbe_browser/assets/record-facets.css",
        "kg_microbe_browser/assets/record-facets-release.json",
    )
    assert all("src/" + asset in source_names for asset in facet_assets)
    assert "src/kg_microbe_embeddings/rollout.yaml" in source_names
    assert "src/kg_microbe_merge_queue/__init__.py" in source_names
    assert "src/kg_microbe_merge_queue/__main__.py" in source_names
    assert "src/kg_microbe_merge_queue/policy.json" in source_names
    viewer_dir = "kg_microbe_embeddings/viewer/"
    viewer_release = json.loads((REPOSITORY_ROOT / "src" / viewer_dir / "release.json").read_bytes())
    assert viewer_release["format_version"] == 1
    assert set(viewer_release["files"]) == {"viewer.js", "viewer.css"}
    for filename in ["release.json", *viewer_release["files"]]:
        assert "src/" + viewer_dir + filename in source_names
    governance_document = json.loads(
        (REPOSITORY_ROOT / "src/kg_microbe_governance/vendored_artifacts.json").read_text(
            encoding="utf-8"
        )
    )
    assert "src/kg_microbe_governance/vendored_artifacts.json" in source_names
    assert "src/kg_microbe_governance/releases/mech-cycle-v2-canary.json" in source_names
    admitted_snapshot = "kg_microbe_governance/releases/edgemech-infrastructure-source-manifest.json"
    assert "src/" + admitted_snapshot in source_names
    private_policy = "kg_microbe_governance/private_audit/scaleup-v1.json"
    assert "src/" + private_policy in source_names
    for artifact in governance_document["artifacts"]:
        assert artifact["source"] in source_names
    assert "src/kg_microbe_config/openclaw_config.yaml" in source_names
    assert "src/kg_microbe_research/__init__.py" in source_names
    assert "src/kg_microbe_research/__main__.py" in source_names
    assert "src/kg_microbe_research/schema/research.yaml" in source_names
    assert "src/kg_microbe_reviews/__main__.py" in source_names
    assert "src/kg_microbe_curation/schema/bundle.json" in source_names
    assert "src/kg_microbe_governance/artifacts/schema/record_review.yaml" in source_names
    assert "src/kg_microbe_governance/artifacts/docs/record-reviews.md" in source_names
    assert (
        "src/kg_microbe_governance/artifacts/tests/test_record_review_contract.py" in source_names
    )
    assert not any(name.startswith("agents/") for name in source_names)
    assert not any(name.startswith("conf/") for name in source_names)
    assert not any(name.startswith("build/") for name in source_names)
    assert not any(
        name == "shared" or name.startswith(("shared/", "src/shared/")) for name in source_names
    )

    # Build from the freshly generated source archive. An in-tree wheel build
    # can copy an ignored, stale build/lib tree and silently resurrect deleted
    # package payloads.
    built = subprocess.run(
        [
            uv,
            "build",
            "--wheel",
            "--no-build-isolation",
            "--out-dir",
            str(wheel_directory),
            str(source_archives[0]),
        ],
        cwd=REPOSITORY_ROOT,
        env=build_environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert built.returncode == 0, built.stdout + built.stderr

    wheels = list(wheel_directory.glob("*.whl"))
    assert len(wheels) == 1
    unpacked = tmp_path / "unpacked"
    with zipfile.ZipFile(wheels[0]) as wheel:
        names = set(wheel.namelist())
        for asset in facet_assets:
            assert wheel.read(asset) == (REPOSITORY_ROOT / "src" / asset).read_bytes()
        assert "kg_microbe_fleet/fleet.yaml" in names
        assert (
            wheel.read("kg_microbe_embeddings/rollout.yaml")
            == (REPOSITORY_ROOT / "src/kg_microbe_embeddings/rollout.yaml").read_bytes()
        )
        assert wheel.read(viewer_dir + "release.json") == (
            REPOSITORY_ROOT / "src" / viewer_dir / "release.json"
        ).read_bytes()
        for filename, checksum in viewer_release["files"].items():
            contents = wheel.read(viewer_dir + filename)
            assert contents == (REPOSITORY_ROOT / "src" / viewer_dir / filename).read_bytes()
            assert hashlib.sha256(contents).hexdigest() == checksum
        assert "kg_microbe_merge_queue/__init__.py" in names
        assert "kg_microbe_merge_queue/__main__.py" in names
        assert "kg_microbe_merge_queue/policy.json" in names
        assert (
            wheel.read("kg_microbe_merge_queue/policy.json")
            == (REPOSITORY_ROOT / "src/kg_microbe_merge_queue/policy.json").read_bytes()
        )
        assert "kg_microbe_governance/vendored_artifacts.json" in names
        assert wheel.read(admitted_snapshot) == (REPOSITORY_ROOT / "src" / admitted_snapshot).read_bytes()
        assert wheel.read(private_policy) == (REPOSITORY_ROOT / "src" / private_policy).read_bytes()
        assert "kg_microbe_evidence/__init__.py" in names
        assert "kg_microbe_evidence/__main__.py" in names
        assert "kg_microbe_evidence/fetch.py" in names
        for artifact in governance_document["artifacts"]:
            assert artifact["source"].removeprefix("src/") in names
        assert "kg_microbe_config/openclaw_config.yaml" in names
        assert "kg_microbe_research/__init__.py" in names
        assert "kg_microbe_research/__main__.py" in names
        assert "kg_microbe_research/schema/research.yaml" in names
        assert "kg_microbe_reviews/__main__.py" in names
        assert "kg_microbe_curation/schema/bundle.json" in names
        assert (
            wheel.read("kg_microbe_governance/artifacts/schema/record_review.yaml")
            == (
                REPOSITORY_ROOT / "src/kg_microbe_governance/artifacts/schema/record_review.yaml"
            ).read_bytes()
        )
        assert "kg_microbe_agents/definitions/dev_workflow/validation_agent.yaml" in names
        assert "conf/fleet.yaml" not in names
        assert "openclaw_config.yaml" not in names
        assert not any(name.startswith("agents/") for name in names)
        assert not any(name.startswith("conf/") for name in names)
        assert not any(name.startswith("build/") for name in names)
        assert not any(name == "shared" or name.startswith("shared/") for name in names)
        entry_points_path = next(
            name for name in names if name.endswith(".dist-info/entry_points.txt")
        )
        entry_points = wheel.read(entry_points_path).decode("utf-8")
        assert "kg-microbe-fleet = kg_microbe_fleet.__main__:main" in entry_points
        assert "kg-microbe-evidence = kg_microbe_evidence.__main__:main" in entry_points
        assert "kg-microbe-embeddings = kg_microbe_embeddings.__main__:main" in entry_points
        assert "kg-microbe-merge-queue = kg_microbe_merge_queue.__main__:main" in entry_points
        assert "kg-microbe-governance = kg_microbe_governance.__main__:main" in entry_points
        assert "kg-microbe-history = kg_microbe_history.__main__:main" in entry_points
        assert "kg-microbe-research = kg_microbe_research.__main__:main" in entry_points
        assert "kg-microbe-reviews = kg_microbe_reviews.__main__:main" in entry_points
        assert "kg-microbe-curation = kg_microbe_curation.__main__:main" in entry_points
        wheel.extractall(unpacked)

    smoke_environment = os.environ.copy()
    smoke_environment.update(
        {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(unpacked),
        }
    )
    smoke_environment.pop("KG_MICROBE_FLEET_MANIFEST", None)
    smoke_code = """
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from importlib.metadata import distribution
from io import StringIO
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import cli as cli_package
import kg_microbe_agents
import kg_microbe_config
import kg_microbe_fleet
import kg_microbe_governance
import kg_microbe_governance.fleet_audit
import kg_microbe_governance.private_scaleup_audit
assert kg_microbe_governance.private_scaleup_audit.load_policy()["repository"] == "CultureBotAI/ScaleupMech"
import kg_microbe_history
import kg_microbe_merge_queue
import kg_microbe_merge_queue.__main__
import kg_microbe_research
import kg_microbe_research.__main__
import kg_microbe_reviews
import kg_microbe_reviews.__main__
import kg_microbe_reviews.aggregate
import kg_microbe_curation
import kg_microbe_curation.__main__
from kg_microbe_curation.contract import validate_bundle, unprocessed_decision
import plugins
from click.testing import CliRunner
from cli.main import cli
from kg_microbe_config import default_config_path
from kg_microbe_fleet import default_manifest_path, load_fleet_manifest
from kg_microbe_governance import load_governance_manifest
from kg_microbe_governance.workflow_pins import load_pin_contract
from kg_microbe_governance.__main__ import main as governance_main
from kg_microbe_history.__main__ import _default_schema_path, main as history_main
from kg_microbe_research.__main__ import (
    build_parser as build_research_parser,
    main as research_main,
)
from kg_microbe_research import (
    StaticProbe,
    build_dry_run_result,
    default_research_schema_path,
    load_availability,
    load_result,
    write_result,
)

unpacked = Path(sys.argv[1]).resolve()
private_help = subprocess.run([sys.executable, "-m", "kg_microbe_governance.private_scaleup_audit", "--help"], capture_output=True, text=True)
assert private_help.returncode == 0, private_help.stderr
assert "preflight" in private_help.stdout and "verify" in private_help.stdout
runtime_modules = (
    cli_package,
    kg_microbe_agents,
    kg_microbe_config,
    kg_microbe_fleet,
    kg_microbe_governance,
    kg_microbe_governance.fleet_audit,
    kg_microbe_history,
    kg_microbe_merge_queue,
    kg_microbe_merge_queue.__main__,
    kg_microbe_research,
    kg_microbe_research.__main__,
    kg_microbe_reviews,
    kg_microbe_reviews.__main__,
    kg_microbe_reviews.aggregate,
    kg_microbe_curation,
    kg_microbe_curation.__main__,
    plugins,
)
for module in runtime_modules:
    module_path = Path(module.__file__).resolve()
    assert module_path.is_relative_to(unpacked), (module.__name__, module_path)
module_path = Path(kg_microbe_fleet.__file__).resolve()
occurrence = "urn:kg-microbe:occurrence:v1:" + "a" * 64
validate_bundle({
    "contract": "kg-microbe-curation/v1", "input_sha256": "b" * 64,
    "occurrence_ids": [occurrence], "decisions": [unprocessed_decision(occurrence)],
    "observations": [], "claims": [], "reviews": [],
})
manifest = load_fleet_manifest()
assert manifest.keys == tuple(json.loads(sys.argv[4]))
assert default_manifest_path() == module_path.parent / "fleet.yaml"
# Importing an editable package or merely declaring package-data can hide a
# missing policy. Exercise the default loader using only the unpacked wheel.
queue_policy = kg_microbe_merge_queue.load_policy()
assert set(queue_policy) == {"claw", *manifest.keys}
queue_rules = kg_microbe_merge_queue.desired_ruleset(queue_policy["claw"])
assert {rule["type"] for rule in queue_rules["rules"]} == {
    "pull_request", "required_status_checks", "merge_queue",
}
# Resolve the installed entry point, then start its parser without allowing a
# GitHub call. Help must work outside a checkout, even without gh installed.
def forbidden_queue_request(*args, **kwargs):
    raise AssertionError("installed-wheel queue smoke must remain offline")
kg_microbe_merge_queue.GitHub.request = forbidden_queue_request
kg_microbe_merge_queue.GitHub.pages = forbidden_queue_request
queue_entry = next(
    entry for entry in distribution("kg-microbe-orchestration").entry_points
    if entry.group == "console_scripts" and entry.name == "kg-microbe-merge-queue"
)
assert queue_entry.load() is kg_microbe_merge_queue.__main__.main
queue_help = StringIO()
with redirect_stdout(queue_help):
    try:
        queue_entry.load()(["--help"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("queue CLI help did not exit through its parser")
assert "{plan,check,apply}" in queue_help.getvalue()
review_entry = next(
    entry for entry in distribution("kg-microbe-orchestration").entry_points
    if entry.group == "console_scripts" and entry.name == "kg-microbe-reviews"
)
assert review_entry.load() is kg_microbe_reviews.__main__.main
assert kg_microbe_reviews.SCHEMA_PATH.resolve() == (
    unpacked / "kg_microbe_governance/artifacts/schema/record_review.yaml"
)
assert review_entry.load()(["validate", sys.argv[3]]) == 0
assert review_entry.load()(["render", "--content", sys.argv[3]]) == 0
assert default_config_path().is_relative_to(unpacked)
governance = load_governance_manifest(fleet_manifest=manifest)
assert len(governance.artifacts) == 26
# Exercise admitted sync through installed resources, with only immutable
# fixture DATA supplied from outside the unpacked wheel. No repository imports
# or network calls can satisfy this installed-package proof.
admitted_path = unpacked / "kg_microbe_governance/releases/edgemech-infrastructure-source-manifest.json"
admitted_raw = admitted_path.read_bytes()
admitted_document = json.loads(admitted_raw)
admitted_payloads = {"src/kg_microbe_governance/vendored_artifacts.json": admitted_raw}
for artifact in admitted_document["artifacts"]:
    payload = (unpacked / artifact["source"].removeprefix("src/")).read_bytes()
    if hashlib.sha256(payload).hexdigest() != artifact["sha256"]:
        payload = (Path(sys.argv[5]) / Path(artifact["source"]).name).read_bytes()
    assert hashlib.sha256(payload).hexdigest() == artifact["sha256"]
    admitted_payloads[artifact["source"]] = payload
kg_microbe_governance.fetch_url = lambda url: admitted_payloads[url.split("/", 6)[-1]]
edge_root = Path(sys.argv[2]).parent / "wheel-edge-consumer"
subprocess.run(["git", "init", "-q", str(edge_root)], check=True)
subprocess.run(["git", "-C", str(edge_root), "remote", "add", "origin",
                "https://github.com/CultureBotAI/EdgeMech"], check=True)
assert len(kg_microbe_governance.plan_sync("edgemech", edge_root,
           "7e672227fb246a8359ad57b6d3975ce5ed329007")) == 20
assert not (edge_root / "scripts").exists()
for name in ("kg_microbe_governance.infrastructure_admission", "kg_microbe_governance.cycle_release_audit"):
    assert Path(sys.modules[name].__file__).resolve().is_relative_to(unpacked)
from kg_microbe_evidence import EvidenceConfig, EvidenceValidator
assert Path(sys.modules["kg_microbe_evidence"].__file__).resolve().is_relative_to(unpacked)
assert EvidenceValidator(unpacked, EvidenceConfig("references_cache")).check_item({"pmid": "1"}).verdict == "NO_QUOTE"
assert load_pin_contract()["uv_version"]
assert governance_main(["list", "--repository", "proteintraitsmech", "--json"]) == 0
from kg_microbe_governance import automatic_private_audit, automatic_private_audit_cli
from kg_microbe_governance import automatic_fleet_component, private_audit_coverage
for module in (automatic_private_audit, automatic_private_audit_cli, automatic_fleet_component, private_audit_coverage):
    assert Path(module.__file__).resolve().is_relative_to(unpacked)
for entry in (automatic_private_audit_cli.main, automatic_fleet_component.main):
    try:
        entry(["--help"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("Installed automatic CLI parser did not handle help")

history_schema = Path(_default_schema_path()).resolve()
assert history_schema.is_relative_to(unpacked)
assert history_schema == (
    unpacked / "kg_microbe_governance/artifacts/schema/history.yaml"
)
history_root = Path(sys.argv[2])
assert history_main([
    "new", "--history-root", str(history_root), "--kind", "record",
    "--slug", "wheel-smoke", "--target-root", "data", "--summary", "smoke",
    "--details", "validated from the unpacked wheel",
]) == 0
assert history_main(["validate", str(history_root), "--structural-only"]) == 0
assert build_research_parser().prog == "kg-microbe-research"
research_profile = history_root.parent / "wheel-research-profile.json"
research_profile.write_text(json.dumps({
    "mech": "CultureMech",
    "target": "offline wheel smoke",
    "evidence_policy": "cite every material claim",
    "default_focus": "primary",
    "focuses": {"primary": {
        "label": "Primary",
        "objective": "Exercise installed triage and policy",
        "source_priorities": [],
        "provider_adjustments": {"asta": 1},
        "stages": {"discovery": {
            "objective": "Find evidence",
            "capabilities": {"academic_search": 1},
        }},
    }},
}), encoding="utf-8")
checked_at = datetime.now(timezone.utc)
research_evidence = history_root.parent / "wheel-availability.json"
research_evidence.write_text(json.dumps({
    "version": 1,
    "providers": {"asta": {
        "status": "available",
        "reason": "offline installed-wheel fixture",
        "checked_at": checked_at.isoformat(),
        "expires_at": (checked_at + timedelta(hours=1)).isoformat(),
        "source": "installed-wheel-smoke",
        "context": "fake credential in isolated subprocess",
    }},
}), encoding="utf-8")
os.environ["ASTA_API_KEY"] = "offline-wheel-fixture"
research_args = [
    "--profile", str(research_profile),
    "--availability-evidence", str(research_evidence),
    "--stage", "discovery", "--provider", "asta", "--json",
]
assert research_main(["triage", *research_args[:4], "--json"]) == 0
assert research_main(["authorize", *research_args]) == 3
assert research_main([
    "authorize", *research_args[:-1], "--apply", "--acknowledge-usage", "--json",
]) == 0
research_schema = default_research_schema_path().resolve()
assert research_schema == unpacked / "kg_microbe_research/schema/research.yaml"
research_target = history_root.parent / "wheel-target.yaml"
research_target.write_text("id: WHEEL:1\\nlabel: Wheel target\\n", encoding="utf-8")
dry_result = build_dry_run_result(
    repository_root=history_root.parent,
    profile_path=research_profile,
    target_path=research_target,
    target_id="WHEEL:1",
    target_label="Wheel target",
    target_type="medium",
    question="Which source-backed facts should be assessed?",
    availability=load_availability(research_evidence),
    environ={"ASTA_API_KEY": "offline-wheel-fixture"},
    probe=StaticProbe(),
    short_id="wheel-smoke",
)
dry_path = history_root.parent / "research/runs/wheel-smoke.yaml"
write_result(dry_path, dry_result, repository_root=history_root.parent)
assert load_result(
    dry_path,
    repository_root=history_root.parent,
    verify_artifacts=True,
    verify_snapshots=True,
)["status"] == "DRY_RUN"
assert callable(cli)
runner = CliRunner()
listed = runner.invoke(cli, ["agent", "list"])
assert listed.exit_code == 0, listed.output
assert "validation_agent" in listed.output
ran = runner.invoke(cli, ["agent", "run", "validation_agent", "--dry-run"])
assert ran.exit_code == 0, ran.output
validated = runner.invoke(cli, ["config", "validate"])
assert validated.exit_code == 0, validated.output
"""
    review_input = tmp_path / "synthetic-wheel-review.json"
    review_input.write_text(json.dumps(review), encoding="utf-8")
    smoked = subprocess.run(
        [
            sys.executable,
            "-c",
            smoke_code,
            str(unpacked),
            str(tmp_path / "wheel-history"),
            str(review_input),
            json.dumps(load_fleet_manifest(
                REPOSITORY_ROOT / "src/kg_microbe_fleet/fleet.yaml"
            ).keys),
            str(REPOSITORY_ROOT / "tests/fixtures/edgemech-admitted-source"),
        ],
        cwd=tmp_path,
        env=smoke_environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert smoked.returncode == 0, smoked.stdout + smoked.stderr
