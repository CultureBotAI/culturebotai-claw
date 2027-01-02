"""Offline structural checks for the authoritative id-label workflow."""

import json
import runpy
import shlex
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ID_LABEL_WORKFLOW = ROOT / ".github" / "workflows" / "id-label-canon.yaml"
FLEET_AUDIT_WORKFLOW = (
    ROOT / ".github" / "workflows" / "governance-fleet-audit.yaml"
)
FLEET_DOCUMENT = yaml.safe_load(
    (ROOT / "src" / "kg_microbe_fleet" / "fleet.yaml").read_text(
        encoding="utf-8"
    )
)
FLEET_KEYS = frozenset(FLEET_DOCUMENT["mechs"])
FLEET_IDENTITIES = {
    key: mech["github"] for key, mech in FLEET_DOCUMENT["mechs"].items()
}
GOVERNANCE_DOCUMENT = json.loads(
    (
        ROOT
        / "src"
        / "kg_microbe_governance"
        / "vendored_artifacts.json"
    ).read_text(encoding="utf-8")
)
CHECKOUT_ACTION = "actions/checkout@11d5960a326750d5838078e36cf38b85af677262"
SETUP_UV_ACTION = "astral-sh/setup-uv@94527f2e458b27549849d47d273a16bec83a01e9"
CANONICAL_ID_LABEL_TESTS = {
    "tests/test_id_label_empty_adapter.py",
    "tests/test_id_label_unknown_prefix.py",
    "tests/test_id_label_plausibility.py",
}


def test_reserved_audit_key_will_not_break_a_later_fleet_admission(monkeypatch) -> None:
    """Run the complete guard with both the future identity and key (#1285)."""
    from kg_microbe_governance.private_scaleup_audit import PRIVATE

    reserved_key = PRIVATE.rsplit("/", 1)[-1].casefold()
    monkeypatch.setitem(globals(), "FLEET_KEYS", FLEET_KEYS | {reserved_key})
    monkeypatch.setitem(globals(), "FLEET_IDENTITIES", {**FLEET_IDENTITIES, reserved_key: PRIVATE})
    test_runtime_mech_checkouts_and_sparse_paths_come_from_manifest()


@pytest.mark.parametrize("selector", ["component", "verifier"])
@pytest.mark.parametrize("case,expected", [
    ("absent", None),
    ("candidate_without_adapter", "require the protected automatic adapter"),
    ("trusted_without_adapter", "require the protected automatic adapter"),
    ("candidate_with_adapter", None),
    ("trusted_with_adapter", None),
    ("wrong_key", "unsupported declaration"),
    ("wrong_identity", "unsupported identity"),
    ("casefold_identity", "unsupported identity"),
])
def test_bootstrap_selectors_follow_protected_identity_and_fail_closed(
    tmp_path, monkeypatch, selector, case, expected,
) -> None:
    """Execute both workflow selectors against a distinct protected identity."""
    from kg_microbe_governance import private_scaleup_audit

    identity = "Example/ReservedLab"
    key = "reservedlab"
    monkeypatch.setattr(private_scaleup_audit, "PRIVATE", identity)
    manifests = {name: json.loads(json.dumps(GOVERNANCE_DOCUMENT))
                 for name in ("control", "fleet/trusted-claw")}
    if case != "absent":
        member_key = "unexpected" if case == "wrong_key" else key
        member_identity = (
            "Example/OtherLab" if case == "wrong_identity"
            else identity.lower() if case == "casefold_identity" else identity
        )
        target = "fleet/trusted-claw" if case.startswith("trusted") else "control"
        manifests[target]["consumers"][member_key] = {
            "github": member_identity, "package_path": "src/reservedlab",
        }
    for name, manifest in manifests.items():
        path = tmp_path / name / "src/kg_microbe_governance/vendored_artifacts.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest))
    installed = case.endswith("with_adapter")
    if installed:
        (tmp_path / "fleet/trusted-claw/src/kg_microbe_governance/automatic_fleet_component.py").write_text(
            "Protected repaired adapter fixture; never executed.\n"
        )
    name = ("Select installed protected automatic adapter" if selector == "component"
            else "Verify exact full coverage or public-only bootstrap")
    workflow = _workflow(FLEET_AUDIT_WORKFLOW)
    run = next(step["run"] for job in workflow["jobs"].values() for step in job["steps"]
               if step.get("name") == name)
    source = run.split("<<'PYCODE'\n", 1)[1].split("\nPYCODE", 1)[0]
    output = tmp_path / "selector-output"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("AUTOMATIC_AVAILABLE", str(installed).lower())
    if expected:
        with pytest.raises(SystemExit, match=expected):
            exec(compile(source, str(FLEET_AUDIT_WORKFLOW), "exec"), {})
        assert not output.exists()
    else:
        exec(compile(source, str(FLEET_AUDIT_WORKFLOW), "exec"), {})
        if selector == "component":
            assert output.read_text() == f"available={str(installed).lower()}\n"


def _workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _steps(path: Path, job: str) -> list[dict]:
    return _workflow(path)["jobs"][job]["steps"]


def _run_steps(path: Path, job: str) -> list[str]:
    return [step["run"] for step in _steps(path, job) if "run" in step]


def test_fleet_audit_is_scheduled_and_unfiltered() -> None:
    text = FLEET_AUDIT_WORKFLOW.read_text(encoding="utf-8")
    assert "schedule:" in text
    assert "  pull_request:\n" in text
    assert "paths:" not in text


def test_id_label_contract_remains_a_nightly_dependency_canary() -> None:
    text = ID_LABEL_WORKFLOW.read_text(encoding="utf-8")
    assert "schedule:" in text
    assert 'cron: "51 6 * * *"' in text


def test_dependency_canary_imports_real_oak_before_offline_behavioral_tests() -> None:
    steps = _steps(ID_LABEL_WORKFLOW, "id-label-contract")
    setup = next(i for i, step in enumerate(steps) if step.get("uses") == SETUP_UV_ACTION)
    install = next(i for i, step in enumerate(steps) if step.get("run") == "uv sync --locked --extra dev")
    python = "uv run --locked --extra dev python"
    smoke = next(
        index for index, step in enumerate(steps)
        if step.get("run")
        == f'{python} -c "from oaklib import get_adapter; assert callable(get_adapter)"'
    )
    behavioral = next(
        index for index, step in enumerate(steps)
        if step.get("run", "").startswith(f"{python} -m pytest ")
    )
    assert setup < install < smoke < behavioral
    assert all("pip install" not in step.get("run", "") for step in steps)
    assert "if" not in steps[smoke]
    assert not steps[smoke].get("continue-on-error", False)


def test_empty_adapter_fixture_runs_with_real_oak_import_blocked(monkeypatch, tmp_path) -> None:
    monkeypatch.setitem(sys.modules, "oaklib", None)
    contract = runpy.run_path(str(
        ROOT / "src/kg_microbe_governance/artifacts/tests/test_id_label_empty_adapter.py"
    ))
    with monkeypatch.context() as fixture:
        contract["test_pool_get_returns_empty_sentinel"](fixture, tmp_path)
    assert sys.modules["oaklib"] is None


def test_fleet_and_governance_manifests_define_the_same_consumers() -> None:
    assert set(GOVERNANCE_DOCUMENT["consumers"]) == FLEET_KEYS
    assert {
        key: consumer["github"]
        for key, consumer in GOVERNANCE_DOCUMENT["consumers"].items()
    } == FLEET_IDENTITIES


@pytest.mark.parametrize("job", ["public-first", "fleet-audit", "verified-fleet"])
def test_fleet_audit_separates_event_candidate_from_protected_checkout(job) -> None:
    checkouts = [
        step
        for step in _steps(FLEET_AUDIT_WORKFLOW, job)
        if step.get("uses", "").startswith("actions/checkout@")
    ]

    assert len(checkouts) == 2
    assert all(step["uses"] == CHECKOUT_ACTION for step in checkouts)
    assert all("repository" not in step.get("with", {}) for step in checkouts)
    by_path = {step["with"]["path"]: step for step in checkouts}
    assert set(by_path) == {"control", "fleet/trusted-claw"}
    assert all(
        step["with"].get("persist-credentials") is False
        for step in checkouts
    )
    trusted = by_path["fleet/trusted-claw"]["with"]
    assert trusted["fetch-depth"] == 0
    assert "ref" not in by_path["control"]["with"]
    assert trusted["ref"] == (
        "${{ github.event_name == 'push' && github.sha || 'refs/heads/main' }}"
    )


def test_runtime_mech_checkouts_and_sparse_paths_come_from_manifest() -> None:
    runs = _run_steps(FLEET_AUDIT_WORKFLOW, "fleet-audit")
    export = next(run for run in runs if "load_governance_manifest" in run)
    checkout = next(run for run in runs if "git clone" in run)
    workflow_text = FLEET_AUDIT_WORKFLOW.read_text(encoding="utf-8")

    assert "manifest.consumers.values()" in export
    assert "manifest.pin_path" in export
    assert "governance-consumers.tsv" in checkout
    assert "kg-microbe-governance list" in checkout
    assert "sparse-checkout set --no-cone" in checkout
    assert "--branch main" in checkout
    assert all(identity not in workflow_text for identity in FLEET_IDENTITIES.values())
    assert all(key not in workflow_text for key in FLEET_KEYS)


def test_fleet_audit_installs_and_syncs_uv_before_audit() -> None:
    steps = _steps(FLEET_AUDIT_WORKFLOW, "fleet-audit")
    uv_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("uses") == SETUP_UV_ACTION
    )
    sync_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("run", "").strip()
        == "uv sync --project fleet/trusted-claw --locked"
    )
    audit_index = next(
        index
        for index, step in enumerate(steps)
        if "audit_args" in step.get("run", "")
        and "kg-microbe-governance" in step.get("run", "")
    )

    assert uv_index < sync_index < audit_index


def test_fleet_audit_authenticates_unanimous_committed_pins_before_audit() -> None:
    steps = _steps(FLEET_AUDIT_WORKFLOW, "fleet-audit")
    pin_index, pin_step = next(
        (index, step)
        for index, step in enumerate(steps)
        if step.get("id") == "fleet-pin"
    )
    auth_index, auth_step = next(
        (index, step)
        for index, step in enumerate(steps)
        if "merge-base --is-ancestor" in step.get("run", "")
    )
    audit_index = next(
        index
        for index, step in enumerate(steps)
        if "audit_args" in step.get("run", "")
        and "kg-microbe-governance" in step.get("run", "")
    )

    pin_run = pin_step["run"]
    assert 'f"HEAD:{pin_path}"' in pin_run
    assert 'rb"[0-9a-f]{40}\\n?"' in pin_run
    assert "set(pins.values())" in pin_run
    # The requirement is that a non-unanimous fleet stops here, before the
    # audit runs. #267 moved the comparison into classify_pin_divergence so it
    # could say WHICH kind of disagreement, and both kinds are still failures.
    # Pinning the old `len(unique) != 1` spelling would have failed on a change
    # that keeps the property exactly -- the same lesson as the `always()`
    # literal in #300.
    assert "classify_pin_divergence" in pin_run
    assert 'kind != "converged"' in pin_run
    assert "raise SystemExit" in pin_run
    assert "GITHUB_OUTPUT" in pin_run
    auth_run = auth_step["run"]
    assert "fleet/trusted-claw cat-file" in auth_run
    assert "fleet/trusted-claw merge-base --is-ancestor" in auth_run
    assert pin_index < auth_index < audit_index


def test_fleet_audit_builds_cli_roots_from_every_manifest_row() -> None:
    audit = next(
        run
        for run in _run_steps(FLEET_AUDIT_WORKFLOW, "fleet-audit")
        if "audit_args" in run and "kg-microbe-governance" in run
    )
    assert "fleet-audit" in audit and "--ref" in audit
    assert "done < fleet/governance-consumers.tsv" in audit
    assert '--target-root "$key=$GITHUB_WORKSPACE/fleet/$key"' in audit
    assert all(key not in audit for key in FLEET_KEYS)


def test_fleet_audit_separately_validates_candidate_authority_contract() -> None:
    candidate = next(
        run
        for run in _run_steps(FLEET_AUDIT_WORKFLOW, "candidate-contracts")
        if "uv sync --project control --locked --extra dev" in run
    )
    assert "uv run --project control --locked --extra dev python -m pytest" in candidate
    assert "control/tests/test_fleet_manifest.py" in candidate
    assert "control/tests/test_kg_microbe_governance.py" in candidate
    assert "control/tests/test_id_label_workflow.py" in candidate
    assert "control/tests/test_authoritative_governance_layout.py" in candidate


def test_behavior_job_runs_exactly_the_three_nested_canonical_suites() -> None:
    steps = _steps(ID_LABEL_WORKFLOW, "id-label-contract")
    pytest_steps = [
        step for step in steps if "python -m pytest" in step.get("run", "")
    ]
    assert len(pytest_steps) == 1
    assert (
        pytest_steps[0].get("working-directory")
        == "src/kg_microbe_governance/artifacts"
    )
    selected = {
        token
        for token in shlex.split(pytest_steps[0]["run"].replace("\\\n", " "))
        if token.endswith(".py") and "test_id_label_" in token
    }
    assert selected == CANONICAL_ID_LABEL_TESTS


def test_workflow_has_no_legacy_hub_or_compatibility_path() -> None:
    text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ID_LABEL_WORKFLOW, FLEET_AUDIT_WORKFLOW)
    )
    legacy_script = "scripts" + "/audit_idlabel_fleet.sh"
    retired_shared_paths = (
        "shared" + "/idlabel",
        "shared" + "/spoke",
    )

    assert legacy_script not in text
    assert "--require-vendored-hub" not in text
    assert all(path not in text for path in retired_shared_paths)



def test_candidate_authority_guard_rejects_a_step_moved_into_the_public_job(tmp_path, monkeypatch):
    document = yaml.safe_load(FLEET_AUDIT_WORKFLOW.read_text())
    candidate_steps = document["jobs"]["candidate-contracts"]["steps"]
    authority = next(step for step in candidate_steps if step.get("name") == "Validate candidate authority contract")
    candidate_steps.remove(authority)
    document["jobs"]["fleet-audit"]["steps"].append(authority)
    path = tmp_path / "moved-authority-workflow.yaml"
    path.write_text(yaml.safe_dump(document))
    monkeypatch.setitem(globals(), "FLEET_AUDIT_WORKFLOW", path)
    with pytest.raises(StopIteration):
        test_fleet_audit_separately_validates_candidate_authority_contract()
