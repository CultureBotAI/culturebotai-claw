"""Offline contract for the read-only cycle-status export (schema_version 1).

Every input here is synthetic and lives under pytest's tmp_path. Each test is
driven by an input where the two sides of its distinction differ.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
import yaml

import kg_microbe_progress as progress
from kg_microbe_fleet import FleetManifest, load_fleet_manifest
from kg_microbe_progress import cycle_status as cs
from kg_microbe_workflows import LEGACY_PARENT_PATH, PARENT_PATH, load_document
from kg_microbe_workflows.__main__ import main as workflows_main
from kg_microbe_workflows.issue_triage import validate_frozen_issue_scope
from kg_microbe_workflows.pr_maintenance_remote import resolve_limit

SUPERVISOR_SPEC = importlib.util.spec_from_file_location(
    "cycle_export_supervisor", Path(__file__).parents[1] / "scripts/mech_session_supervisor.py")
supervisor = importlib.util.module_from_spec(SUPERVISOR_SPEC)
SUPERVISOR_SPEC.loader.exec_module(supervisor)

NOW = "2026-11-30T05:10:00+00:00"
SEEN = "2026-11-30T05:05:00+00:00"
LATER = "2026-11-30T05:08:00+00:00"
OLD = "2026-11-30T03:00:00+00:00"
FROZEN = "2026-11-30T04:00:00Z"
MANIFEST = load_fleet_manifest()
KEY, OTHER, THIRD, FOURTH = "traitmech", "culturemech", "dufmech", "habitatmech"
PARENTS = {
    "1.0.0": LEGACY_PARENT_PATH,
    "2.0.0": PARENT_PATH.with_name("mech-cycle-v2.0.yaml"),
    "2.1.0": PARENT_PATH,
}


def github(key):
    return cs.CLAW_GITHUB if key == cs.CLAW_KEY else MANIFEST.mechs[key].github


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value))


def effective(tmp_path, version, key, host="host-a"):
    parent = load_document(PARENTS[version].read_bytes())
    return {
        "parent_id": parent["id"], "parent_version": parent["version"],
        "parent_sha256": "1" * 64, "profile_sha256": "2" * 64, "schema_sha256": "3" * 64,
        "parent_repository": "CultureBotAI/culturebotai-claw", "parent_revision": "a" * 40,
        "profile_id": f"{key}-workflow", "profile_version": "1.0.0", "repository_key": key,
        "github_repository": github(key), "adaptation_skill": ".claude/skills/local/SKILL.md",
        "stages": [{"stage": item["stage"], "key": item["key"], "goal_text": item["goal_text"],
                    "skill_paths": [".claude/skills/local/SKILL.md"], "applicability": "enabled",
                    "required_outputs": item["required_outputs"]} for item in parent["stages"]],
        "sources": [{"path": str(tmp_path / host / "PRIVATE_SOURCE" / f"{kind}.yaml"),
                     "sha256": digit * 64, "kind": kind}
                    for kind, digit in (("parent", "1"), ("profile", "2"), ("schema", "3"))],
        "closure_policy": copy.deepcopy(parent["closure_policy"]),
    }


def make_runtime(tmp_path, name="run-one", keys=(KEY,), *, heartbeat=SEEN, running=True,
                 stop=False):
    root = tmp_path / name
    targets = [{"repository_key": key, "github_repository": github(key),
                "native_session_id": "PRIVATE_SESSION", "pid": 4242, "tty": "PRIVATE_TTY",
                "root": str(tmp_path / "PRIVATE_ROOT" / key),
                "workflow_profile_path": str(tmp_path / "PRIVATE_PROFILE" / key)} for key in keys]
    write(root / "config.json", {"run_id": name, "targets": targets})
    if heartbeat is not None:
        write(root / "heartbeat.json", {"pid": 4242, "updated_at": heartbeat, "running": running})
    if stop:
        write(root / "STOP", "")
    return root


def save(root, key, ledger):
    write(root / key / "ledger.json", ledger)


def repin(ledger):
    ledger["workflow"]["sha256"] = progress.digest(ledger["workflow"]["effective"])


def make_ledger(tmp_path, root, key=KEY, *, version="2.1.0", stage=3, cycle=1, phase="waiting",
                observed=SEEN, host="host-a", **extra):
    ledger = {
        "schema_version": 2, "run_id": root.name, "repository_key": key, "cycle": cycle,
        "stage": stage, "created_at": "2026-11-29T00:00:00+00:00", "last_observed_at": observed,
        "completed_stages": [], "phase": phase,
        "blocked_reason": "PRIVATE_REASON busy/background/queued",
        "adopted_goal": {"conversation_id": "PRIVATE_CONVERSATION"}, "awaiting_goal": False,
        "actions": {"a": {"message": "PRIVATE_MESSAGE"}}, "baseline_head": "b" * 40,
        "active_profile_path": str(root.parent / "PRIVATE_PROFILE" / key),
    }
    pinned = effective(tmp_path, version, key, host)
    ledger.update(workflow={"sha256": progress.digest(pinned), "effective": pinned},
                  cycle_versions={str(number): version for number in range(1, cycle + 1)},
                  parent_version=version)
    ledger.update(extra)
    save(root, key, ledger)
    return ledger


def durability(state="healthy", at=SEEN):
    observation = {"schema_version": "1.0.0", "observed_at": at, "status": state,
                   "alert": state != "healthy", "complete": state != "unknown",
                   "repository_count": 1, "unpushed_commits": 0 if state == "healthy" else 2,
                   "at_risk_files": 0, "overdue_files": 0}
    return observation


def write_status(root, key=KEY, *, phase="waiting", updated=SEEN, blocker=None,
                 session=None, with_durability=True):
    decision = {"phase": phase, "reason": "PRIVATE_DECISION_REASON"}
    if blocker is not None:
        decision["blocker"] = blocker
    write(root / key / "status.json", {
        "run_id": root.name, "repository_key": key, "phase": phase, "decision": decision,
        "updated_at": updated, "observation": {"summary": "PRIVATE_OBSERVATION"},
        "current_goal": "PRIVATE_GOAL", "last_step": "PRIVATE_STEP",
        "agent_progress": "PRIVATE_PROGRESS", "receipt_template": {"note": "PRIVATE_TEMPLATE"},
        "completion_receipt_path": str(root / key / "completion.json"),
        "session_durability": (session or durability()) if with_durability else None,
    })


def issue_scope(key=KEY, count=2):
    issues = [{"number": number, "title": f"PRIVATE_ISSUE_TITLE {number}",
               "labels": ["severity:low"], "updatedAt": "2026-11-29T00:00:00Z"}
              for number in range(1, count + 1)]
    snapshot = {"repository": github(key), "frozen_at": FROZEN, "issues": issues,
                "complete": True, "total_count": count, "pages": 1}
    content = json.dumps(snapshot, sort_keys=True, indent=2) + "\n"
    return {"sha256": hashlib.sha256(content.encode()).hexdigest(), "content": content,
            "frozen_at": FROZEN, "issues": issues}


def pr_scope(key=KEY, *, limit=25, source="default", drafts=(False, True, False)):
    rows = [{"number": index + 1, "title": f"PRIVATE_PR_TITLE {index}",
             "updatedAt": "2026-11-29T00:00:00Z", "is_draft": draft, "head_sha": "c" * 40,
             "base_sha": "d" * 40, "head_branch": "PRIVATE_BRANCH", "base_branch": "main",
             "checks_state": "unknown", "mergeability": "unknown", "failing_checks": [],
             "checks_complete": False, "check_count": 0} for index, draft in enumerate(drafts)]
    snapshot = {"repository": github(key), "frozen_at": FROZEN, "complete": True,
                "total_count": len(rows), "pages": 1, "open_non_draft_limit": limit,
                "limit_source": source, "prs": rows}
    content = json.dumps(snapshot, indent=2, sort_keys=True) + "\n"
    return {"sha256": hashlib.sha256(content.encode()).hexdigest(), "content": content,
            "frozen_at": FROZEN, "prs": rows, "open_non_draft_limit": limit, "limit_source": source}


def closure(cycle, stage, *, status="merged", version="2.1.0", stage_key=None, evidence=None,
            verified_at=SEEN):
    verification = {"verified_at": verified_at, "status": status, "head_sha": "e" * 40}
    if status == "merged":
        verification.update(pr_number=7, merge_commit_sha="f" * 40, merged_at=SEEN)
    record = {"stage": stage, "cycle": cycle, "receipt_sha256": "0" * 64,
              "goal_identity": {"conversation_id": "PRIVATE_CONVERSATION"},
              "verification": verification, "completion_authority": "verified_receipt",
              "parent_version": version, "workflow_sha256": "9" * 64}
    if stage_key is not None:
        record["stage_key"] = stage_key
    if evidence is not None:
        record["goal_evidence_snapshot"] = evidence
    return record


def triage_evidence(groups):
    budget = {"limit_seconds": 14400, "selected_group_ids": [f"G-{n}" for n in range(groups)],
              "work_intervals": []}
    if groups:
        budget.update(critical_high_completed_at="2026-11-29T09:00:00Z",
                      started_at="2026-11-29T10:00:00Z", ended_at="2026-11-29T12:30:00Z")
    else:
        budget["unused_reason"] = "PRIVATE_UNUSED_REASON"
    return {"outcome": "completed", "issue_triage": {"budget": budget}}


def export(*roots, now=NOW, manifest=MANIFEST, **kwargs):
    return cs.build_export(list(roots), manifest=manifest, now=datetime.fromisoformat(now), **kwargs)


def row(document, key=KEY, run=None):
    return next(item for item in document["repositories"] if item["repository_key"] == key
                and (run is None or item["run_key"] == progress.run_key(run)))


def run_cli(capsys, *args):
    try:
        code = workflows_main(["cycle-status-export", *[str(arg) for arg in args]])
    except SystemExit as exited:  # argparse usage errors and --help leave through SystemExit
        code = exited.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def fleet(tags, limits=None, keys=(KEY, OTHER, THIRD, FOURTH)):
    return FleetManifest(
        {key: replace(MANIFEST.get(key), tags=tags.get(key, ()),
                      open_pr_limit=(limits or {}).get(key)) for key in keys},
        MANIFEST.capability_catalogue, MANIFEST.vendored_governance, MANIFEST.source,
    )


def clean(tmp_path, keys=(KEY,), **kwargs):
    root = make_runtime(tmp_path, keys=keys, **kwargs)
    for key in keys:
        make_ledger(tmp_path, root, key)
        write_status(root, key)
    return root


def test_clean_export_is_ok_and_exit_zero(tmp_path):
    document, code = export(clean(tmp_path))
    assert code == 0, document["warnings"]
    assert document["complete"] is True and document["warnings"] == []
    assert row(document)["state"] == "ok"
    assert document["network"] == "none" and document["schema_version"] == 1


def test_mandatory_flag_derives_from_stage_key_not_number(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY, version="1.0.0", stage=4)
    make_ledger(tmp_path, root, OTHER, version="2.1.0", stage=4)
    document, _ = export(root)
    assert (row(document)["stage_key"], row(document)["mandatory_stage"]) == ("record_review", True)
    assert (row(document, OTHER)["stage_key"], row(document, OTHER)["mandatory_stage"]) == (
        "protein_examples", False)


def test_stage_plan_mandatory_sets_per_parent_version(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER, THIRD))
    make_ledger(tmp_path, root, KEY, version="2.0.0")
    make_ledger(tmp_path, root, OTHER, version="2.1.0")
    make_ledger(tmp_path, root, THIRD, version="1.0.0")
    document, _ = export(root)
    plans = {key: [entry["mandatory"] for entry in row(document, key)["stage_plan"]]
             for key in (KEY, OTHER, THIRD)}
    seven = [True, False, False, False, True, True, True]
    assert plans == {KEY: seven, OTHER: seven, THIRD: [False, False, False, True, True, True]}


def test_mandatory_stage_not_enabled_is_state_invalid_even_with_valid_pin(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    ledger = make_ledger(tmp_path, root, KEY)
    make_ledger(tmp_path, root, OTHER)
    ledger["workflow"]["effective"]["stages"][4].update(
        applicability="not_applicable", applicability_reason="not needed")
    repin(ledger)
    save(root, KEY, ledger)
    document, code = export(root)
    assert (row(document)["state"], row(document)["error_code"]) == (
        "state_invalid", "mandatory_stage_not_enabled")
    assert row(document)["stage_plan"] is None
    assert row(document, OTHER)["state"] == "ok"
    assert code == 2 and document["complete"] is False


def test_workflow_pin_mismatch_is_state_invalid(tmp_path):
    root = make_runtime(tmp_path)
    ledger = make_ledger(tmp_path, root)
    ledger["workflow"]["effective"]["stages"][0]["goal_text"] += " edited"
    save(root, KEY, ledger)
    document, code = export(root)
    assert (row(document)["state"], row(document)["error_code"]) == (
        "state_invalid", "workflow_pin_mismatch")
    assert code == 2


def test_portable_profile_hash_ignores_only_source_paths(tmp_path):
    roots = {}
    for name, host in (("run-a", "host-a"), ("run-b", "host-b"), ("run-c", "host-a"),
                       ("run-d", "host-a")):
        roots[name] = make_runtime(tmp_path, name)
        ledger = make_ledger(tmp_path, roots[name], host=host)
        if name == "run-c":
            ledger["workflow"]["effective"]["profile_sha256"] = "4" * 64
        if name == "run-d":
            ledger["workflow"]["effective"]["sources"][1]["sha256"] = "5" * 64
        repin(ledger)
        save(roots[name], KEY, ledger)
    document, _ = export(*roots.values())
    rows = {name: row(document, run=name) for name in roots}
    assert rows["run-a"]["effective_profile_hash"] == rows["run-b"]["effective_profile_hash"]
    assert rows["run-a"]["workflow_sha256"] != rows["run-b"]["workflow_sha256"]
    assert rows["run-c"]["effective_profile_hash"] != rows["run-a"]["effective_profile_hash"]
    assert rows["run-d"]["effective_profile_hash"] != rows["run-a"]["effective_profile_hash"]


def test_frozen_stage1_pr_limit_wins_over_manifest(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=1, issue_scope=issue_scope(),
                pr_scope=pr_scope(limit=40, source="manifest"))
    document, _ = export(root, manifest=fleet({}, {KEY: 30}))
    assert row(document)["open_pr_limit"] == {"value": 40, "source": "manifest", "frozen": True}
    assert row(document)["stage1_inventory_status"]["prs"]["non_draft_count"] == 2


def test_pr_limit_after_stage1_reads_current_cycle_archive(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=3, cycle=2)
    write(root / KEY / "cycles/cycle-000001/pr-scope.json", pr_scope(limit=10, source="manifest"))
    write(root / KEY / "cycles/cycle-000002/pr-scope.json", pr_scope(limit=40, source="manifest"))
    document, _ = export(root, manifest=fleet({}, {KEY: 30}))
    assert row(document)["open_pr_limit"] == {
        "value": 40, "source": "archived_stage1_scope", "frozen": True}


def test_pr_limit_falls_back_to_manifest_unfrozen_without_scope(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=3, cycle=2)
    document, _ = export(root, manifest=fleet({}, {KEY: 30}))
    assert row(document)["open_pr_limit"] == {"value": 30, "source": "manifest", "frozen": False}


def test_pr_limit_not_applicable_before_parent_2_1(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, version="2.0.0")
    document, _ = export(root)
    assert row(document)["open_pr_limit"] == {
        "value": None, "source": "not_applicable_parent_version", "frozen": False}


def test_tampered_issue_scope_is_invalid_not_absent(tmp_path):
    root = make_runtime(tmp_path)
    scope = issue_scope()
    scope["content"] = scope["content"].replace("PRIVATE_ISSUE_TITLE 1", "PRIVATE_ISSUE_TITLE 9")
    make_ledger(tmp_path, root, stage=1, issue_scope=scope, pr_scope=pr_scope())
    write_status(root)
    document, code = export(root)
    assert row(document)["state"] == "ok"
    assert row(document)["stage1_inventory_status"]["issues"]["state"] == "invalid"
    assert row(document)["stage1_inventory_status"]["prs"]["state"] == "frozen"
    assert any(item.startswith("frozen_scope_invalid:") for item in document["warnings"])
    assert code == 2


def test_stage1_inventory_pending_freshness_and_parent_2_0_prs(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY, stage=1, freshness_initial_pending=True)
    make_ledger(tmp_path, root, OTHER, version="2.0.0", stage=1, issue_scope=issue_scope(OTHER))
    document, _ = export(root)
    pending = row(document)["stage1_inventory_status"]
    assert (pending["issues"]["state"], pending["prs"]["state"]) == (
        "pending_freshness", "pending_freshness")
    legacy = row(document, OTHER)["stage1_inventory_status"]
    assert legacy["issues"]["state"] == "frozen" and legacy["issues"]["count"] == 2
    assert legacy["prs"]["state"] == "not_required_parent_2_0"
    assert row(document)["stage1_budget_state"]["state"] == "not_started"


def test_budget_comes_from_verified_closure_never_completion_json(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY, stage=2, cycle=2, completed_stages=[
        closure(2, 1, stage_key="open_issue_triage", evidence=triage_evidence(2))])
    write(root / KEY / "completion.json", {"goal_outputs": triage_evidence(1)})
    make_ledger(tmp_path, root, OTHER, stage=1, issue_scope=issue_scope(OTHER),
                pr_scope=pr_scope(OTHER))
    write(root / OTHER / "completion.json", {"goal_outputs": triage_evidence(1)})
    document, _ = export(root)
    budget = row(document)["stage1_budget_state"]
    assert budget == {"state": "consumed", "selected_group_count": 2, "limit_seconds": 14400,
                      "started_at": "2026-11-29T10:00:00+00:00",
                      "ended_at": "2026-11-29T12:30:00+00:00", "elapsed_seconds": 9000}
    assert row(document, OTHER)["stage1_budget_state"]["state"] == "unobservable"


def test_budget_ignores_previous_cycle_closure(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    previous = [closure(2, 1, stage_key="open_issue_triage", evidence=triage_evidence(2))]
    make_ledger(tmp_path, root, KEY, stage=1, cycle=3, completed_stages=previous,
                issue_scope=issue_scope(), pr_scope=pr_scope())
    make_ledger(tmp_path, root, OTHER, stage=2, cycle=3, completed_stages=previous)
    document, _ = export(root)
    assert row(document)["stage1_budget_state"]["state"] == "unobservable"
    assert row(document, OTHER)["stage1_budget_state"]["state"] == "no_verified_closure"


def test_unused_budget_and_blocked_verified_triage_is_invalid(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY, stage=2, completed_stages=[
        closure(1, 1, stage_key="open_issue_triage", evidence=triage_evidence(0))])
    blocked = triage_evidence(2)
    blocked["outcome"] = "blocked"
    make_ledger(tmp_path, root, OTHER, stage=2, completed_stages=[
        closure(1, 1, stage_key="open_issue_triage", evidence=blocked)])
    document, code = export(root)
    assert row(document)["stage1_budget_state"]["state"] == "unused"
    assert row(document, OTHER)["stage1_budget_state"]["state"] == "invalid"
    assert code == 2


def test_closure_obligations_split_remote_and_local_by_parent(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY, stage=3, completed_stages=[closure(1, 2)])
    make_ledger(tmp_path, root, OTHER, version="2.0.0", stage=3,
                completed_stages=[closure(1, 2, version="2.0.0")])
    for key in (KEY, OTHER):
        write_status(root, key)
    document, code = export(root)
    current = row(document)["closure_obligations"]
    assert [item["step"] for item in current["remote"]] == list(cs.REMOTE_STEPS)
    assert [item["step"] for item in current["local"]] == [
        "delete_branch.local", "delete_worktree", "checkout_ready", "session_durability"]
    assert {item["status"] for item in current["remote"] + current["local"]} == {"verified"}
    assert current["goal"] == {"cycle": 1, "stage": 2, "parent_version": "2.1.0"}
    older = {item["step"]: item for item in row(document, OTHER)["closure_obligations"]["local"]}
    assert (older["delete_worktree"]["status"], older["delete_worktree"]["reason"]) == (
        "not_required", "parent_version")
    assert older["delete_branch.local"]["status"] == "verified"
    assert code == 0


def test_no_change_predecessor_marks_pr_steps_not_required(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=3, completed_stages=[closure(1, 2, status="no_changes")])
    write_status(root)
    document, _ = export(root)
    obligations = row(document)["closure_obligations"]
    statuses = {item["step"]: (item["status"], item["reason"])
                for item in obligations["remote"] + obligations["local"]}
    assert statuses["merge"] == ("not_required", "no_change_closure")
    assert statuses["delete_branch.local"] == ("not_required", "no_change_closure")
    assert statuses["checkout_ready"] == ("verified", None)
    assert row(document)["revision"]["last_verified_head"] == "e" * 40


def test_offline_host_local_obligations_unknown_never_verified(tmp_path):
    root = make_runtime(tmp_path, heartbeat=OLD, running=False, stop=True)
    make_ledger(tmp_path, root, stage=3, completed_stages=[closure(1, 2)])
    write_status(root, session=durability("healthy", SEEN))
    document, code = export(root)
    obligations = row(document)["closure_obligations"]
    assert {item["status"] for item in obligations["remote"]} == {"verified"}
    assert {(item["status"], item["reason"]) for item in obligations["local"]} == {
        ("unknown", "host_unobserved")}
    assert f"local_cleanup_unverifiable:{progress.run_key('run-one')}" in document["warnings"]
    assert document["runs"][0]["supervisor"]["observation"] == "stale"
    assert code == 3


def test_stale_durability_alone_makes_local_obligations_unobserved(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=3, completed_stages=[closure(1, 2)])
    write_status(root, session=durability("healthy", OLD))
    document, code = export(root)
    assert {item["status"] for item in row(document)["closure_obligations"]["local"]} == {"unknown"}
    assert code == 3


def test_missing_ledger_is_not_initialized_and_makes_no_external_call(tmp_path, monkeypatch):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, OTHER)

    def refuse(*args, **kwargs):
        raise AssertionError("the export must not start a process or open a socket")

    for owner, name in ((subprocess, "run"), (subprocess, "Popen"), (socket, "socket"),
                        (socket, "create_connection")):
        monkeypatch.setattr(owner, name, refuse)
    document, code = export(root)
    assert (row(document)["state"], row(document)["error_code"]) == ("not_initialized", "ledger_absent")
    assert row(document, OTHER)["state"] == "ok"
    assert not (root / KEY / "ledger.json").exists()
    assert code == 2


def _corrupt(case, root, ledger):
    path = root / KEY / "ledger.json"
    if case == "duplicate_key":
        path.write_text(json.dumps(ledger)[:-1] + ', "stage": 3}')
    elif case == "symlink":
        target = root.parent / "elsewhere.json"
        target.write_text(json.dumps(ledger))
        path.unlink()
        path.symlink_to(target)
    elif case == "truncated":
        path.write_text(json.dumps(ledger)[:40])
    elif case == "foreign_run_id":
        save(root, KEY, {**ledger, "run_id": "another-run"})
    elif case == "foreign_repository_key":
        save(root, KEY, {**ledger, "repository_key": THIRD})
    elif case == "stage_8_under_2_1":
        save(root, KEY, {**ledger, "stage": 8})
    elif case == "cycle_version_conflict":
        save(root, KEY, {**ledger, "cycle_versions": {"1": "2.0.0"}})
    elif case == "unhashable_schema_version":
        save(root, KEY, {**ledger, "schema_version": [2]})
    elif case == "unhashable_applicability":
        ledger["workflow"]["effective"]["stages"][1]["applicability"] = ["enabled"]
        repin(ledger)
        save(root, KEY, ledger)
    elif case == "unhashable_verification_status":
        broken = closure(1, 2)
        broken["verification"]["status"] = ["merged"]
        save(root, KEY, {**ledger, "completed_stages": [broken]})
    elif case == "legacy_cycle_versions_list":
        save(root, KEY, {"schema_version": 1, "run_id": root.name, "repository_key": KEY,
                         "stage": 2, "last_observed_at": SEEN, "cycle_versions": ["1.0.0"],
                         "completed_stages": [closure(1, 1, version=None)]})
    elif case == "repository_directory_is_file":
        shutil.rmtree(root / KEY)
        (root / KEY).write_text("not a directory")


CORRUPT_CASES = {
    "duplicate_key": "unreadable_ledger", "symlink": "unreadable_ledger",
    "truncated": "unreadable_ledger", "foreign_run_id": "identity_mismatch",
    "foreign_repository_key": "identity_mismatch", "stage_8_under_2_1": "stage_out_of_range",
    "cycle_version_conflict": "cycle_version_conflict",
    "unhashable_schema_version": "malformed_ledger",
    "unhashable_applicability": "malformed_ledger",
    "unhashable_verification_status": "malformed_ledger",
    "legacy_cycle_versions_list": "malformed_ledger",
    "repository_directory_is_file": "unreadable_ledger",
}


def test_corrupt_ledger_variants_are_row_scoped_state_invalid(tmp_path, case):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    ledger = make_ledger(tmp_path, root, KEY)
    make_ledger(tmp_path, root, OTHER)
    _corrupt(case, root, ledger)
    document, code = export(root)
    assert (row(document)["state"], row(document)["error_code"]) == (
        "state_invalid", CORRUPT_CASES[case])
    assert row(document, OTHER)["state"] == "ok"
    assert code == 2


test_corrupt_ledger_variants_are_row_scoped_state_invalid = pytest.mark.parametrize(
    "case", sorted(CORRUPT_CASES))(test_corrupt_ledger_variants_are_row_scoped_state_invalid)

HOLD_CASES = ("blocked", "requires_intervention", "closure_blocked", "requires_migration",
              "unavailable", "freshness")


def test_held_phases_and_freshness_blocker_are_reported_not_advanced(tmp_path, case):
    root = make_runtime(tmp_path)
    phase = "waiting" if case == "freshness" else case
    make_ledger(tmp_path, root, stage=5, cycle=2, phase=phase)
    write_status(root, phase=phase,
                 blocker="repository_freshness" if case == "freshness" else None)
    document, code = export(root)
    status = row(document)["status"]
    assert status["held"] is True
    if case == "freshness":
        assert status["blocker_code"] == "repository_freshness_hold"
        assert status["hold_reasons"] == ["repository_freshness_hold"]
    else:
        assert status["phase"] == case and "held_phase" in status["hold_reasons"]
    assert (row(document)["cycle"], row(document)["stage"]) == (2, 5)
    assert code == 3


test_held_phases_and_freshness_blocker_are_reported_not_advanced = pytest.mark.parametrize(
    "case", HOLD_CASES)(test_held_phases_and_freshness_blocker_are_reported_not_advanced)


def test_stop_and_policy_notification_hold(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER), stop=True, running=True)
    make_ledger(tmp_path, root, KEY, policy_notification_required=True)
    make_ledger(tmp_path, root, OTHER)
    document, _ = export(root)
    assert row(document)["status"]["hold_reasons"] == [
        "stop_requested", "policy_notification_required"]
    assert row(document, OTHER)["status"]["hold_reasons"] == ["stop_requested"]


def test_status_json_newer_than_unsaved_ledger_is_reported_separately(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, phase="waiting", observed=SEEN)
    write_status(root, phase="unavailable", updated=LATER)
    document, _ = export(root)
    status = row(document)["status"]
    assert status["phase"] == "waiting"
    assert status["latest_tick"] == {"phase": "unavailable", "blocker": None,
                                     "observed_at": LATER}
    assert status["held"] is True and status["hold_reasons"] == ["latest_tick_held_phase"]


def _strings(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


def test_privacy_no_native_identity_paths_or_free_text(tmp_path, capsys):
    root = make_runtime(tmp_path, "run-private-id", keys=(KEY, OTHER))
    ledger = make_ledger(tmp_path, root, KEY, stage=1, issue_scope=issue_scope(),
                         pr_scope=pr_scope(), completed_stages=[closure(1, 7)])
    ledger["workflow"]["effective"]["stages"][1].update(
        applicability="blocked", applicability_reason="PRIVATE_APPLICABILITY_REASON")
    repin(ledger)
    save(root, KEY, ledger)
    write(root / KEY / "cycles/cycle-000001/issue-scope.json", ledger["issue_scope"])
    write_status(root, KEY)
    make_ledger(tmp_path, root, OTHER, stage=2, completed_stages=[
        closure(1, 1, stage_key="open_issue_triage", evidence=triage_evidence(0))])
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert code in {0, 3} and out
    document = json.loads(out)
    assert row(document)["stage1_inventory_status"]["issues"]["state"] == "frozen"
    assert "PRIVATE" not in out
    assert "conversation" not in out and "run_id" not in out
    assert "run-private-id" not in out and str(tmp_path) not in out
    assert not any(value.startswith("/") for value in _strings(document))


def test_output_bytes_deterministic_and_location_independent(tmp_path, capsys):
    root = clean(tmp_path / "first")
    make_ledger(tmp_path / "first", root, KEY, completed_stages=[closure(1, 2)])
    first = run_cli(capsys, "--runtime", root, "--now", NOW)
    again = run_cli(capsys, "--runtime", root, "--now", NOW)
    moved = shutil.copytree(root, tmp_path / "second" / "deeper" / root.name, symlinks=True)
    elsewhere = run_cli(capsys, "--runtime", moved, "--now", NOW)
    assert first[0] == 0 and first[1]
    assert first == again == elsewhere


def test_public_projection_never_falls_back_to_full_fleet(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY)
    make_ledger(tmp_path, root, OTHER)
    hidden = {OTHER: ("exclude-from-public",), THIRD: ("exclude-from-public",)}
    full, _ = export(root, manifest=fleet(hidden))
    assert [item["repository_key"] for item in full["repositories"]] == [KEY, OTHER]
    assert full["unsupervised_repository_keys"] == [THIRD, FOURTH]
    public, _ = export(root, manifest=fleet(hidden), public=True)
    assert [item["repository_key"] for item in public["repositories"]] == [KEY]
    assert public["unsupervised_repository_keys"] == [FOURTH]
    private = {key: ("exclude-from-public",) for key in (KEY, OTHER, THIRD, FOURTH)}
    empty, _ = export(root, manifest=fleet(private), public=True)
    assert empty["repositories"] == [] and empty["unsupervised_repository_keys"] == []


def test_repository_key_filter_and_unknown_key(tmp_path):
    root = clean(tmp_path, keys=(KEY, OTHER))
    document, _ = export(root, repository_keys=[OTHER])
    assert [item["repository_key"] for item in document["repositories"]] == [OTHER]
    assert document["unsupervised_repository_keys"] == []
    with pytest.raises(cs.ExportInputError):
        export(root, repository_keys=["notamech"])


def test_cli_exit_codes_and_usage_error_is_1(tmp_path, capsys):
    root = clean(tmp_path / "clean")
    assert run_cli(capsys, "--runtime", root, "--now", NOW)[0] == 0
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", NOW, "--bogus")
    assert (code, out) == (1, "")
    assert run_cli(capsys)[:2] == (1, "")
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", "2026-11-30T05:10:00")
    assert (code, out) == (1, "")
    broken = make_runtime(tmp_path / "broken")
    (broken / "config.json").write_text('{"run_id": "broken", "targets": [')
    code, out, _ = run_cli(capsys, "--runtime", broken, "--now", NOW)
    assert (code, out) == (1, "")
    partial = make_runtime(tmp_path / "partial")
    code, out, _ = run_cli(capsys, "--runtime", partial, "--now", NOW)
    assert code == 2 and json.loads(out)["complete"] is False
    stale = clean(tmp_path / "stale")
    code, out, _ = run_cli(capsys, "--runtime", stale, "--now", "2026-11-30T06:00:00+00:00",
                           "--max-age-seconds", 3600)
    assert code == 0
    code, out, _ = run_cli(capsys, "--runtime", stale, "--now", "2026-11-30T06:00:00+00:00")
    document = json.loads(out)
    assert code == 3 and document["complete"] is True
    assert row(document)["status"]["stale"] is True
    with pytest.raises(SystemExit) as existing:
        workflows_main(["validate"])
    assert existing.value.code == 2


def test_runtime_identity_failures_exit_1(tmp_path):
    root = clean(tmp_path)
    with pytest.raises(cs.ExportInputError):
        export(root, root)
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    with pytest.raises(cs.ExportInputError):
        export(alias)
    spoofed = make_runtime(tmp_path, "spoofed")
    config = json.loads((spoofed / "config.json").read_text())
    config["targets"][0]["github_repository"] = "CultureBotAI/NotTraitMech"
    write(spoofed / "config.json", config)
    with pytest.raises(cs.ExportInputError):
        export(spoofed)
    (root / "heartbeat.json").write_text('{"updated_at": "never", "running": true}')
    with pytest.raises(cs.ExportInputError):
        export(root)


def test_output_refuses_runtime_and_writes_atomically(tmp_path, capsys):
    root = clean(tmp_path)
    before = sorted(path.relative_to(root) for path in root.rglob("*"))
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", NOW,
                           "--output", root / "exports" / "status.json")
    assert (code, out) == (1, "")
    link = tmp_path / "link"
    link.symlink_to(root)
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", NOW,
                           "--output", link / "status.json")
    assert (code, out) == (1, "")
    assert sorted(path.relative_to(root) for path in root.rglob("*")) == before
    victim = tmp_path / "victim.json"
    victim.write_text("keep")
    pointer = tmp_path / "out" / "pointer.json"
    pointer.parent.mkdir()
    pointer.symlink_to(victim)
    assert run_cli(capsys, "--runtime", root, "--now", NOW, "--output", pointer)[0] == 1
    assert victim.read_text() == "keep"
    target = tmp_path / "out" / "status.json"
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", NOW, "--output", target)
    assert (code, out) == (0, "")
    stdout = run_cli(capsys, "--runtime", root, "--now", NOW)[1]
    assert target.read_bytes() == stdout.encode()
    assert [path.name for path in target.parent.iterdir() if path.name.startswith(".")] == []


def test_stage_zero_is_not_started_not_infrastructure(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=0)
    document, _ = export(root)
    current = row(document)
    assert (current["stage_key"], current["mandatory_stage"], current["applicability"]) == (
        None, False, None)
    assert current["stage1_budget_state"]["state"] == "not_started"
    assert current["state"] == "ok"


def test_stage_key_parity_with_supervisor_workflow_stage_key(tmp_path):
    for version, count in (("1.0.0", 6), ("2.0.0", 7), ("2.1.0", 7)):
        for stage in range(0, count + 1):
            name = f"run-{version.replace('.', '-')}-{stage}"
            root = make_runtime(tmp_path, name)
            ledger = make_ledger(tmp_path, root, version=version, stage=stage)
            document, _ = export(root)
            assert row(document)["stage_key"] == supervisor.workflow_stage_key(ledger), (version, stage)
            assert row(document)["stage_count"] == supervisor.last_stage(ledger)


def test_packaged_frozen_issue_scope_matches_supervisor(tmp_path):
    target = {"github_repository": github(KEY)}
    good = issue_scope()
    tampered = {**good, "content": good["content"].replace("severity:low", "severity:lox")}
    drifted = {**good, "frozen_at": "2026-11-30T04:00:01Z"}
    assert validate_frozen_issue_scope(good, github(KEY))["frozen_at"] == FROZEN
    supervisor.validate_frozen_issue_scope(good, target)
    for scope in (tampered, drifted):
        with pytest.raises(ValueError):
            validate_frozen_issue_scope(scope, github(KEY))
        with pytest.raises(Exception):
            supervisor.validate_frozen_issue_scope(scope, target)


def test_open_pr_limit_resolution_matches_remote_resolver(tmp_path):
    data = yaml.safe_load(MANIFEST.source.read_text())
    data["mechs"][KEY]["open_pr_limit"] = 30
    path = tmp_path / "fleet.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    pinned = load_fleet_manifest(path)
    assert pinned.get(KEY).open_pr_limit == 30
    for key in (cs.CLAW_KEY, *pinned.keys):
        assert cs.resolve_open_pr_limit(key, pinned) == resolve_limit(key, github(key), path)
    assert cs.resolve_open_pr_limit(KEY, pinned) == (30, "manifest")
    assert cs.resolve_open_pr_limit(OTHER, pinned) == (25, "default")


def test_legacy_schema_v1_ledger_requires_migration(tmp_path):
    root = make_runtime(tmp_path)
    save(root, KEY, {"schema_version": 1, "run_id": root.name, "repository_key": KEY, "stage": 5,
                     "phase": "requires_migration", "last_observed_at": SEEN,
                     "completed_stages": [], "adopted_goal": None, "awaiting_goal": False,
                     "actions": {}, "created_at": SEEN})
    write_status(root, phase="requires_migration")
    document, code = export(root)
    legacy = row(document)
    assert legacy["state"] == "ok" and legacy["status"]["phase"] == "requires_migration"
    assert (legacy["stage"], legacy["stage_key"], legacy["stage_count"]) == (5, None, 4)
    assert legacy["applicability"] == {"value": "unknown", "reason_recorded": False}
    assert (legacy["effective_profile_hash"], legacy["workflow_sha256"]) == (None, None)
    assert "legacy_migration_required" in legacy["status"]["hold_reasons"]
    assert code == 3


def test_claw_target_accepted_only_with_exact_identity(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, cs.CLAW_KEY))
    make_ledger(tmp_path, root, KEY)
    make_ledger(tmp_path, root, cs.CLAW_KEY, stage=3)
    document, _ = export(root)
    assert [item["repository_key"] for item in document["repositories"]] == [cs.CLAW_KEY, KEY]
    assert row(document, cs.CLAW_KEY)["open_pr_limit"] == {
        "value": 25, "source": "default", "frozen": False}
    config = json.loads((root / "config.json").read_text())
    config["targets"][1]["github_repository"] = "CultureBotAI/culturebotai-claw-fork"
    write(root / "config.json", config)
    with pytest.raises(cs.ExportInputError):
        export(root)


def test_state_revision_ignores_observation_times_but_tracks_state(tmp_path):
    root = make_runtime(tmp_path)
    ledger = make_ledger(tmp_path, root, completed_stages=[closure(1, 2)])
    write_status(root)
    first, _ = export(root)
    ledger["last_observed_at"] = LATER
    save(root, KEY, ledger)
    write(root / "heartbeat.json", {"updated_at": LATER, "running": True})
    write_status(root, updated=LATER, session=durability("healthy", LATER))
    later, _ = export(root, now="2026-11-30T05:12:00+00:00")
    assert later["repositories"] != first["repositories"]
    assert later["state_revision"] == first["state_revision"]
    assert later["state_revision"] == cs.state_revision(later["repositories"])
    save(root, KEY, {**ledger, "stage": 4})
    advanced, _ = export(root)
    assert advanced["state_revision"] != first["state_revision"]


def test_document_observed_at_is_oldest_ok_row(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER, THIRD))
    make_ledger(tmp_path, root, KEY, observed=LATER)
    make_ledger(tmp_path, root, OTHER, observed=SEEN)
    document, _ = export(root)
    assert document["observed_at"] == SEEN
    assert row(document, THIRD)["state"] == "not_initialized"
    empty = make_runtime(tmp_path, "empty")
    assert export(empty)[0]["observed_at"] is None


def test_future_observation_is_state_invalid(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, observed="2026-11-30T06:00:00+00:00")
    document, code = export(root)
    assert row(document)["error_code"] == "future_observation" and code == 2


def test_enum_constants_match_schema():
    schema = yaml.safe_load(cs.SCHEMA_PATH.read_text())
    enums = {name: list(value["permissible_values"]) for name, value in schema["enums"].items()}
    assert enums["RowState"] == list(cs.ROW_STATES)
    assert enums["HeartbeatObservation"] == list(cs.HEARTBEAT_OBSERVATIONS)
    assert enums["BlockerCode"] == list(cs.BLOCKER_CODES)
    assert enums["HoldReason"] == list(cs.HOLD_REASONS)
    assert enums["Applicability"] == list(cs.APPLICABILITY)
    assert enums["PRLimitSource"] == list(cs.PR_LIMIT_SOURCES)
    assert enums["InventoryState"] == list(cs.INVENTORY_STATES)
    assert enums["BudgetState"] == list(cs.BUDGET_STATES)
    assert enums["ObligationStatus"] == list(cs.OBLIGATION_STATUSES)
    assert enums["RemoteStep"] == list(cs.REMOTE_STEPS)
    assert enums["LocalStep"] == list(cs.LOCAL_STEPS)
    assert set(enums["Phase"]) == progress.PHASES
    assert set(cs.HELD_PHASES) <= progress.PHASES

    def alternatives(name):
        pattern = schema["types"][name]["pattern"]
        return pattern[len("^("):pattern.index(")")].split("|")

    assert alternatives("ErrorCode") == list(cs.ERROR_CODES)
    assert alternatives("TickBlocker") == list(cs.TICK_BLOCKERS)
    assert alternatives("ObligationReason") == list(cs.OBLIGATION_REASONS)
    assert alternatives("WarningCode") == list(cs.WARNING_CODES)
    assert alternatives("CurrentStageKey") == enums["StageKey"]


def test_schema_rejects_unknown_keys_and_values(tmp_path):
    document, _ = export(clean(tmp_path))
    for mutate in (
        lambda doc: doc["repositories"][0]["status"].update(extra=True),
        lambda doc: doc["repositories"][0].update(state="fine"),
        lambda doc: doc["repositories"][0].pop("revision"),
        lambda doc: doc.update(warnings=["made_up:" + "0" * 24]),
        lambda doc: doc["repositories"][0].update(error_code="made_up"),
    ):
        altered = copy.deepcopy(document)
        mutate(altered)
        altered["state_revision"] = cs.state_revision(altered["repositories"])
        with pytest.raises(progress.ProgressError):
            cs.validate_document(altered)


def test_packaged_schema_ships_with_the_wheel_data():
    from importlib.resources import files

    schema = files("kg_microbe_progress").joinpath("schema/cycle-status-export.yaml")
    assert schema.is_file()
    assert os.path.basename(str(cs.SCHEMA_PATH)) == "cycle-status-export.yaml"
