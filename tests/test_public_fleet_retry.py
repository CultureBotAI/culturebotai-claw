"""The protected audit gets one fresh runner only on a typed quota handoff."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

from kg_microbe_governance import automatic_fleet_component as component
from kg_microbe_governance import automatic_private_audit_cli as cli
from kg_microbe_governance import private_scaleup_audit as manual
from kg_microbe_governance.public_repository_metadata import PublicMetadataFailure
from kg_microbe_merge_queue import workflow_errors

WORKFLOW = Path(__file__).parents[1] / ".github/workflows/governance-fleet-audit.yaml"
QUOTA = "anonymous_quota_exhausted"
MARKER = f"reason={QUOTA}\n"
PUBLIC = "CultureBotAI/PublicMech"
SHA = "a" * 40


@pytest.fixture(scope="module")
def jobs():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def step(job, identifier):
    return next(s for s in job["steps"] if s.get("id") == identifier)


@pytest.fixture
def invoke(monkeypatch, tmp_path):
    marker = tmp_path / "output"
    marker.touch()
    monkeypatch.setenv("GITHUB_OUTPUT", str(marker))
    monkeypatch.setattr(cli, "integer", lambda name: 1)
    monkeypatch.setattr(cli, "protected_runtime", lambda *args: SHA)
    monkeypatch.setattr(manual, "GitHubRead", lambda token: object())
    monkeypatch.setattr(component.auto, "parent_binding", lambda *a, **k: {"protected_main_sha": SHA})

    receipt = tmp_path / "receipt.json"

    def run(job, failure):
        monkeypatch.setenv("GITHUB_JOB", job)
        monkeypatch.setattr(component, "public_component", failure)
        code = component.main([
            "--trusted-root", str(tmp_path), "--workspace", str(tmp_path / "work"),
            "--output", str(receipt), "--checkout-sha", SHA,
        ])
        assert not receipt.exists()
        return code, marker.read_text()

    return run


@pytest.mark.parametrize("job,stage,status,remaining,expected", [
    ("public-first", "public_metadata", 403, "0", MARKER),
    ("public-first", "public_metadata", 429, "0", MARKER),
    ("public-first", "public_metadata", 403, "1", ""),
    ("public-first", "public_metadata", 503, "0", ""),
    ("public-first", "public_clone", 403, "0", ""),
    ("public-first", "public_metadata", None, "0", ""),
    ("fleet-audit", "public_metadata", 403, "0", ""),
])
def test_only_typed_first_quota_can_request_handoff(
    invoke, job, stage, status, remaining, expected,
):
    def fail(*args):
        with component.diagnostic_stage(stage):
            if status is None:
                raise RuntimeError(MARKER)
            raise PublicMetadataFailure(PUBLIC, "http_error", status, {
                "X-RateLimit-Remaining": remaining, "X-RateLimit-Reset": "1900000000",
            }, frozenset({PUBLIC}))

    assert invoke(job, fail) == (2, expected)


def test_output_write_error_is_final_and_does_not_disclose_paths(invoke, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path))  # A directory cannot receive a marker.

    def fail(*args):
        with component.diagnostic_stage("public_metadata"):
            raise PublicMetadataFailure(PUBLIC, "http_error", 403, {
                "X-RateLimit-Remaining": "0",
            }, frozenset({PUBLIC}))

    assert invoke("public-first", fail) == (1, "")
    error = capsys.readouterr().err
    assert "quota_handoff_failed code=filesystem_error" in error
    assert str(tmp_path) not in error


def test_queue_and_protected_runtime_still_require_the_public_gate(jobs):
    assert set(jobs) == {"candidate-contracts", "public-first", "fleet-audit", "verified-fleet"}
    first, gate = jobs["public-first"], jobs["fleet-audit"]
    assert first["needs"] == "candidate-contracts"
    assert gate["needs"] == ["candidate-contracts", "public-first"]
    assert gate["name"] == "public-fleet"
    assert first["outputs"] == {"disposition": "${{ steps.classify.outputs.disposition }}"}
    assert first["steps"][:6] == gate["steps"][:6]
    assert first["steps"][0]["run"] == '''echo "CLAW_AUDIT_START=$(python3 -c 'import time; print(time.monotonic())')" >> "$GITHUB_ENV"'''
    assert first["steps"][5]["id"] == "automatic"
    for job in (first, gate):
        assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] == 20
        assert job["permissions"] == {"contents": "read", "actions": "read"}
        assert "if" not in job and not job.get("continue-on-error")
        assert not any(s.get("continue-on-error") for s in job["steps"])
        assert [s.get("id") for s in job["steps"][6:8]] == ["audit", "publish"]
    assert len(first["steps"]) == 9 and first["steps"][8]["id"] == "classify"
    assert gate["steps"][8]["id"] == "require-complete"
    assert "if" not in first["steps"][8] and "if" not in gate["steps"][8]
    audit = step(first, "audit")
    assert audit["if"] == "steps.automatic.outputs.available == 'true'"
    assert step(gate, "audit") == {**audit, "if": (
        audit["if"] + " && needs.public-first.outputs.disposition == 'anonymous_quota_exhausted'"
    )}
    assert step(first, "publish") == step(gate, "publish")
    assert step(gate, "publish")["if"] == (
        "steps.audit.outcome == 'success' && steps.audit.outputs.reason == ''"
    )
    inputs = {
        "MODE": "${{ steps.automatic.outputs.available }}",
        "AUDIT": "${{ steps.audit.outcome }}",
        "REASON": "${{ steps.audit.outputs.reason }}",
        "PUBLISH": "${{ steps.publish.outcome }}",
    }
    assert step(first, "classify")["env"] == inputs
    assert step(gate, "require-complete")["env"] == {
        **inputs, "FIRST_RESULT": "${{ needs.public-first.result }}",
        "FIRST": "${{ needs.public-first.outputs.disposition }}",
    }
    assert workflow_errors(WORKFLOW.read_text(), ["fleet-audit"]) == []


def shell(step, tmp_path, **env):
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step["run"]], cwd=tmp_path,
        env={"PATH": os.defpath, "GITHUB_OUTPUT": str(tmp_path / "output"), **env},
        text=True, capture_output=True, timeout=5,
    )


@pytest.mark.parametrize("job,code,marker,receipt,ok", [
    ("public-first", 0, "", True, True),
    ("public-first", 0, "", False, False),
    ("public-first", 2, MARKER, False, True),
    ("public-first", 2, "", False, False),
    ("public-first", 1, MARKER, False, False),
    ("public-first", 2, MARKER + "unexpected=1\n", False, False),
    ("public-first", 2, MARKER, True, False),
    ("public-first", 0, MARKER, True, False),
    ("fleet-audit", 0, "", True, True),
    ("fleet-audit", 2, MARKER, False, False),
    ("fleet-audit", 2, "", False, False),
])
def test_actual_command_never_interprets_log_text_as_a_retry(
    jobs, tmp_path, job, code, marker, receipt, ok,
):
    uv = tmp_path / "uv"
    uv.write_text(
        '#!/bin/bash\nset -eu\nprintf "%s" "$SIGNAL" >> "$GITHUB_OUTPUT"\n'
        'printf "%s\\n" "reason=anonymous_quota_exhausted" >&2\n'
        'printf "%s\\n" "$@" > args\n'
        'if [[ $RECEIPT == yes ]]; then printf "{}" > "${!#}"; fi\nexit "$CODE"\n'
    )
    uv.chmod(0o755)
    (tmp_path / "fleet/report").mkdir(parents=True)
    (tmp_path / "output").touch()
    result = shell(
        step(jobs[job], "audit"), tmp_path, PATH=str(tmp_path) + os.pathsep + os.defpath,
        GITHUB_JOB=job, GITHUB_WORKSPACE=str(tmp_path), CANDIDATE_SHA=SHA, CODE=str(code),
        SIGNAL=marker, RECEIPT="yes" if receipt else "no",
    )
    assert (result.returncode == 0) is ok, result.stderr
    assert (tmp_path / "args").read_text().splitlines() == [
        "run", "--project", "fleet/trusted-claw", "--locked", "--no-dev", "python", "-m",
        "kg_microbe_governance.automatic_fleet_component", "--trusted-root",
        str(tmp_path / "fleet/trusted-claw"), "--workspace", str(tmp_path / "fleet/automatic-public"),
        "--checkout-sha", SHA, "--output", str(tmp_path / "fleet/report/receipt.json"),
    ]


@pytest.mark.parametrize("mode,audit,reason,publish,expected", [
    ("true", "success", "", "success", "complete"),
    ("true", "success", QUOTA, "skipped", QUOTA),
    ("false", "skipped", "", "skipped", "legacy"),
    ("", "skipped", "", "skipped", None),
    ("true", "skipped", "", "skipped", None),
    ("true", "cancelled", QUOTA, "skipped", None),
    ("true", "failure", QUOTA, "skipped", None),
    ("true", "success", QUOTA, "success", None),
    ("true", "success", "", "skipped", None),
    ("true", "success", "", "cancelled", None),
    ("true", "success", "transport_refused", "skipped", None),
])
def test_first_attempt_disposition(jobs, tmp_path, mode, audit, reason, publish, expected):
    result = shell(step(jobs["public-first"], "classify"), tmp_path,
                   MODE=mode, AUDIT=audit, REASON=reason, PUBLISH=publish)
    assert (result.returncode == 0) is (expected is not None)
    output = tmp_path / "output"
    if expected is None:
        assert not output.exists()
    else:
        assert output.read_text() == f"disposition={expected}\n"


@pytest.mark.parametrize("first,result,mode,audit,publish,reason,ok", [
    ("complete", "success", "true", "skipped", "skipped", "", True),
    (QUOTA, "success", "true", "success", "success", "", True),
    ("legacy", "success", "false", "skipped", "skipped", "", True),
    ("legacy", "success", "true", "skipped", "skipped", "", False),
    (QUOTA, "success", "false", "success", "success", "", False),
    (QUOTA, "success", "true", "skipped", "skipped", "", False),
    (QUOTA, "success", "true", "failure", "skipped", "", False),
    (QUOTA, "success", "true", "cancelled", "skipped", "", False),
    (QUOTA, "success", "true", "success", "skipped", "", False),
    (QUOTA, "success", "true", "success", "cancelled", "", False),
    (QUOTA, "success", "true", "success", "success", QUOTA, False),
    ("complete", "success", "true", "success", "success", "", False),
    ("complete", "skipped", "true", "skipped", "skipped", "", False),
    ("complete", "cancelled", "true", "skipped", "skipped", "", False),
    (QUOTA, "failure", "true", "success", "success", "", False),
    ("", "success", "true", "skipped", "skipped", "", False),
    ("transport_refused", "success", "true", "success", "success", "", False),
])
def test_public_gate_accepts_only_the_selected_complete_attempt(
    jobs, tmp_path, first, result, mode, audit, publish, reason, ok,
):
    check = shell(step(jobs["fleet-audit"], "require-complete"), tmp_path, FIRST_RESULT=result,
                  FIRST=first, MODE=mode, AUDIT=audit, REASON=reason, PUBLISH=publish)
    assert (check.returncode == 0) is ok
