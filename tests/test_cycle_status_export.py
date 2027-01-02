"""Offline contract for the read-only cycle-status export (schema_version 1).

Every input here is synthetic and lives under pytest's tmp_path. Each test is
driven by an input where the two sides of its distinction differ.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import tomllib
from dataclasses import replace
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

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
# The supervisor writes status.json after it saves the ledger, so the tick a
# sweep writes is newer than that sweep's last_observed_at (SEEN by default). Until
# the next sweep rewrites status.json, its ledger save makes the tick older (#1328).
TICK = "2026-11-30T05:05:30+00:00"
# The next sweep's observation: after TICK, before that sweep's status.json write.
NEXT_SEEN = "2026-11-30T05:05:45+00:00"
FRESHNESS_REASON = "repository freshness held: PRIVATE_FRESHNESS_DETAIL"
LEDGER_REASON = object()  # write_status default: the saved ledger's blocked_reason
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
        # A private placeholder (never emitted) with no reason-specific blocker code
        # (#1351, #1355).
        "blocked_reason": "PRIVATE_REASON native execution is unknown",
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


def write_status(root, key=KEY, *, phase="waiting", updated=TICK, blocker=None,
                 session=None, with_durability=True, goal=None, reason=LEDGER_REASON):
    """Like the supervisor, record the tick's cycle and stage from the saved ledger, and
    its decision reason as the ledger's blocked_reason (both come from one decision)."""
    ledger_path = root / key / "ledger.json"
    saved = json.loads(ledger_path.read_text()) if ledger_path.is_file() else {}
    decision = {"phase": phase,
                "reason": saved.get("blocked_reason") if reason is LEDGER_REASON else reason}
    if blocker is not None:
        decision["blocker"] = blocker
    if goal is None:
        goal = (saved.get("cycle", 1), saved.get("stage", 0))
    write(root / key / "status.json", {
        "run_id": root.name, "repository_key": key, "cycle": goal[0], "stage": goal[1],
        "phase": phase, "decision": decision,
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


@pytest.mark.parametrize("version", ["2.0.0", "2.1.0"])
def test_live_triage_clock_survives_restart_without_reset_or_private_group_names(tmp_path, monkeypatch, version):
    from kg_microbe_workflows.issue_triage import POLICY

    root = make_runtime(tmp_path)
    ledger = make_ledger(tmp_path, root, version=version, stage=1, actions={},
                         issue_scope=issue_scope(), pr_scope=pr_scope() if version == "2.1.0" else None)
    ledger["workflow"]["effective"]["issue_triage_policy"] = POLICY
    repin(ledger)
    save(root, KEY, ledger)
    config = json.loads((root / "config.json").read_text())
    config.update(runtime_dir=str(root), port_pressure={"mode": "off"})
    config["targets"][0]["default_branch"] = "main"
    monkeypatch.setattr(supervisor.time, "time", lambda: datetime.fromisoformat(SEEN).timestamp())
    monkeypatch.setattr(supervisor, "now", lambda: SEEN)
    path = root / KEY / "ledger.json"

    def tick(selection, **changes):
        # Each observer starts with only the previous sweep's files.
        instance = supervisor.Supervisor(config, native=SimpleNamespace(), notifier=SimpleNamespace(),
                                         runner=lambda *_a, **_kw: pytest.fail("no external commands"))
        monkeypatch.setattr(instance, "observe", lambda *_a, **_kw: {"ready": False, "observed_at": SEEN})
        monkeypatch.setattr(instance, "baseline", lambda *_: None)
        monkeypatch.setattr(instance, "durability", lambda *_: durability())
        progress = {key: ledger[key] for key in ("run_id", "repository_key", "stage", "cycle")}
        progress.update(goal_identity=ledger["adopted_goal"], updated_at=SEEN, phase="working")
        if selection is not None:
            progress["deferred_budget"] = selection
        progress.update(changes)
        write(root / KEY / "progress.json", progress)
        instance.sweep(apply=False)
        assert "private-group" not in (root / "dashboard.json").read_text()
        before = path.read_bytes()
        document, _ = export(root)
        assert path.read_bytes() == before and "private-group" not in json.dumps(document)
        return row(document)["stage1_budget_state"]

    start = "2026-11-30T05:00:00Z"
    one = {"started_at": start, "selected_group_ids": ["private-group-a"]}
    assert tick(one, cycle=99)["state"] == "unobservable"
    assert tick(one, updated_at=OLD.replace("2026-11-30", "2026-11-27"))["state"] == "unobservable"
    assert tick(dict(one, started_at="2026-11-30T05:06:00Z"))["state"] == "unobservable"
    empty = tick({"selected_group_ids": []})
    first = tick(one)
    assert first == {"state": "active", "selected_group_count": 1, "limit_seconds": 14400,
                     "started_at": "2026-11-30T05:00:00+00:00", "ended_at": None,
                     "elapsed_seconds": 600, "remaining_seconds": 13800}
    assert empty["state"] == "not_started" and empty["started_at"] is None
    assert tick(None) == first
    assert tick(dict(one, started_at="2026-11-30T05:04:00Z")) == first
    assert tick(dict(one, selected_group_ids=["changed"])) == first
    two = dict(one, selected_group_ids=["private-group-a", "private-group-b"])
    assert tick(two) == dict(first, selected_group_count=2)
    assert tick(dict(two, selected_group_ids=["a", "b", "c"])) == dict(first, selected_group_count=2)
    saved = json.loads(path.read_text())
    assert saved["deferred_budget"]["selected_group_ids"] == two["selected_group_ids"]
    later, _ = export(root, now="2026-11-30T09:01:00+00:00")
    expired = row(later)["stage1_budget_state"]
    assert expired["elapsed_seconds"] == 14460 and expired["remaining_seconds"] == 0
    saved["adopted_goal"] = {"conversation_id": "other"}
    save(root, KEY, saved)
    assert row(export(root)[0])["stage1_budget_state"]["state"] == "unobservable"
    saved["adopted_goal"] = ledger["adopted_goal"]
    saved["deferred_budget"] = {"malformed": True}
    save(root, KEY, saved)
    assert tick(two)["state"] == "unobservable"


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


def test_no_change_predecessor_keeps_the_steps_validate_receipt_requires(tmp_path):
    # validate_receipt requires, for a no_changes receipt too, a complete review
    # with no remaining findings at the final head and checkout readiness (#1305).
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=3, completed_stages=[closure(1, 2, status="no_changes")])
    write_status(root)
    document, code = export(root)
    obligations = row(document)["closure_obligations"]
    statuses = {item["step"]: (item["status"], item["reason"])
                for item in obligations["remote"] + obligations["local"]}
    exempt = ("not_required", "no_change_closure")
    assert statuses == {
        "commit_and_push_pr": exempt, "independent_adversarial_review": ("verified", None),
        "make_issues": exempt, "address_issues": exempt, "independent_rereview": exempt,
        "verify_checks": exempt, "merge": exempt, "delete_branch.remote": exempt,
        "delete_branch.local": exempt, "delete_worktree": exempt,
        "checkout_ready": ("verified", None), "session_durability": ("verified", None),
    }
    review = next(item for item in obligations["remote"]
                  if item["step"] == "independent_adversarial_review")
    assert review["required"] is True and review["evidence_at"] == SEEN
    assert row(document)["revision"]["last_verified_head"] == "e" * 40
    assert code == 0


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
    # A cold schema build must be offline too, whatever ran before this test.
    cs.json_schema.cache_clear()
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
    elif case in EFFECTIVE_EDITS:
        EFFECTIVE_EDITS[case](ledger["workflow"]["effective"])
        repin(ledger)
        save(root, KEY, ledger)
    elif case in LEDGER_EDITS:
        save(root, KEY, {**ledger, **LEDGER_EDITS[case]})
    elif case == "status_truncated":
        write_status(root)
        (root / KEY / "status.json").write_text('{"run_id": "run-one", "repos')
    elif case == "status_foreign_run_id":
        write_status(root)
        status = json.loads((root / KEY / "status.json").read_text())
        write(root / KEY / "status.json", {**status, "run_id": "another-run"})
    elif case == "record_contradicts_cycle_history":
        # The record says 2.0.0 while the ledger's cycle history says 2.1.0 for
        # cycle 1; the supervisor would pick the history, the export refuses.
        save(root, KEY, {**ledger, "completed_stages": [closure(1, 2, version="2.0.0")]})


def _swap_stage_keys(effective):
    stages = effective["stages"]
    stages[1]["key"], stages[2]["key"] = stages[2]["key"], stages[1]["key"]


EFFECTIVE_EDITS = {
    "unknown_parent_version": lambda effective: effective.update(parent_version="9.9.9"),
    "closure_policy_reordered": lambda effective: effective["closure_policy"]["steps"].reverse(),
    "stage_keys_swapped": _swap_stage_keys,
    "bool_stage_in_plan": lambda effective: effective["stages"][0].update(stage=True),
    "float_stage_in_plan": lambda effective: effective["stages"][0].update(stage=1.0),
}
LEDGER_EDITS = {
    "cycle_zero": {"cycle": 0},
    "observation_not_a_time": {"last_observed_at": "yesterday"},
    "observation_overflows_utc": {"last_observed_at": "0001-01-01T00:30:00+01:00"},
    "schema_version_3": {"schema_version": 3},
}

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
    "unknown_parent_version": "unsupported_parent_version",
    "closure_policy_reordered": "closure_policy_mismatch",
    "stage_keys_swapped": "stage_key_mismatch",
    "bool_stage_in_plan": "malformed_ledger",
    "float_stage_in_plan": "malformed_ledger",
    "cycle_zero": "invalid_cycle",
    "observation_not_a_time": "invalid_observation",
    "observation_overflows_utc": "invalid_observation",
    "schema_version_3": "unsupported_ledger_schema",
    "status_truncated": "unreadable_status",
    "status_foreign_run_id": "identity_mismatch",
    "record_contradicts_cycle_history": "cycle_version_conflict",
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
    # The supervisor writes a freshness hold as phase blocked (SUP:2896).
    phase = "blocked" if case == "freshness" else case
    make_ledger(tmp_path, root, stage=5, cycle=2, phase=phase,
                blocked_reason=FRESHNESS_REASON if case == "freshness" else None)
    write_status(root, phase=phase,
                 blocker="repository_freshness" if case == "freshness" else None)
    document, code = export(root)
    status = row(document)["status"]
    assert status["held"] is True
    if case == "freshness":
        assert status["blocker_code"] == "repository_freshness_hold"
        assert status["hold_reasons"] == [
            "held_phase", "latest_tick_held_phase", "repository_freshness_hold"]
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
    empty, code = export(root, manifest=fleet(private), public=True)
    assert empty["repositories"] == [] and empty["unsupervised_repository_keys"] == []
    # No row describes no goal cycle: a warning and exit 3, never exit 0 (#1321).
    assert (empty["warnings"], empty["runs"], empty["complete"], code) == (
        ["no_rows_selected"], [], True, 3)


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
        with pytest.raises(supervisor.SupervisorError):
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
    write_status(root, updated="2026-11-30T05:08:30+00:00", session=durability("healthy", LATER))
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
        # Every code group of the pattern, e.g. WarningCode's run-scoped, key-scoped
        # and unscoped branches.
        groups = re.findall(r"\(([a-z_|]+)\)", schema["types"][name]["pattern"])
        return [code for group in groups for code in group.split("|")]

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
        lambda doc: doc.update(warnings=[f"held:{KEY}"]),
        lambda doc: doc.update(warnings=[f"requested_key_unsupervised:{'0' * 24}/{KEY}"]),
        lambda doc: doc.update(warnings=[f"no_rows_selected:{'0' * 24}"]),
        lambda doc: doc["repositories"][0].update(error_code="made_up"),
    ):
        altered = copy.deepcopy(document)
        mutate(altered)
        altered["state_revision"] = cs.state_revision(altered["repositories"])
        with pytest.raises(progress.ProgressError):
            cs.validate_document(altered)


def test_schema_is_declared_package_data():
    # The wheel ships only what package-data declares (include-package-data is
    # false); this checks the declaration rather than building a wheel.
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    setuptools = project["tool"]["setuptools"]
    assert setuptools["include-package-data"] is False
    globs = setuptools["package-data"]["kg_microbe_progress"]
    relative = cs.SCHEMA_PATH.relative_to(Path(cs.__file__).parent).as_posix()
    assert relative == "schema/cycle-status-export.yaml"
    assert any(PurePosixPath(relative).match(pattern) for pattern in globs), globs


def test_output_guard_compares_directory_identity_not_spelling(tmp_path, capsys, monkeypatch):
    # Emulate a resolver that keeps an alias's spelling, as macOS does for a
    # case-variant path (#1306): only a device/inode comparison can see through it.
    root = clean(tmp_path)
    ledger = (root / KEY / "ledger.json").read_bytes()
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: self.absolute())
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW,
                             "--output", alias / KEY / "ledger.json")
    assert (code, out) == (1, "") and "inside a supervisor runtime" in err
    assert (root / KEY / "ledger.json").read_bytes() == ledger
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", NOW,
                           "--output", alias / "new-directory" / "status.json")
    assert (code, out) == (1, "") and not (root / "new-directory").exists()


def test_output_guard_refuses_case_variant_runtime_path(tmp_path, capsys):
    root = clean(tmp_path)
    variant = root.parent / root.name.upper()
    if not variant.exists() or not os.path.samefile(variant, root):
        pytest.skip("filesystem is case-sensitive: a case variant is another directory")
    ledger = (root / KEY / "ledger.json").read_bytes()
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW,
                             "--output", variant / KEY / "ledger.json")
    assert (code, out) == (1, "") and "inside a supervisor runtime" in err
    assert (root / KEY / "ledger.json").read_bytes() == ledger


def two_runs(tmp_path):
    shown = clean(tmp_path)
    hidden = make_runtime(tmp_path, "run-hidden", keys=(OTHER,), heartbeat=OLD)
    make_ledger(tmp_path, hidden, OTHER)
    write_status(hidden, OTHER)
    return shown, hidden


def test_public_and_key_projections_scope_runs_and_run_warnings(tmp_path):
    shown, hidden = two_runs(tmp_path)
    manifest = fleet({OTHER: ("exclude-from-public",)})
    unscoped, code = export(shown, hidden, manifest=manifest)
    assert code == 3 and f"supervisor_heartbeat_stale:{progress.run_key('run-hidden')}" in (
        unscoped["warnings"])
    for kwargs in ({"public": True}, {"repository_keys": [KEY]}):
        document, code = export(shown, hidden, manifest=manifest, **kwargs)
        assert (code, document["warnings"]) == (0, []), kwargs
        assert [item["run_key"] for item in document["runs"]] == [progress.run_key("run-one")]
        assert progress.run_key("run-hidden") not in cs.canonical_bytes(document).decode()
    nothing, code = export(hidden, manifest=manifest, public=True)
    # The hidden run's stale heartbeat stays out; the empty selection itself warns.
    assert (nothing["runs"], nothing["repositories"], code) == ([], [], 3)
    assert nothing["warnings"] == ["no_rows_selected"]


def test_durability_alert_only_for_a_real_alert(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER, THIRD, FOURTH))
    for key in (KEY, OTHER, THIRD, FOURTH):
        make_ledger(tmp_path, root, key)
    write_status(root, KEY, session=durability("alert"))
    write_status(root, OTHER, with_durability=False)
    write_status(root, FOURTH, session=durability("unknown"))
    document, code = export(root)
    tag = progress.run_key("run-one")
    assert sorted(document["warnings"]) == sorted([
        f"durability_alert:{tag}/{KEY}", f"durability_unverified:{tag}/{OTHER}",
        f"durability_unverified:{tag}/{THIRD}", f"durability_unverified:{tag}/{FOURTH}"])
    reasons = {key: row(document, key)["closure_obligations"]["local"][3]["reason"]
               for key in (KEY, OTHER, THIRD, FOURTH)}
    assert reasons == {KEY: "durability_alert", OTHER: "not_collected", THIRD: "not_observed",
                       FOURTH: "durability_unknown"}
    assert code == 3


def test_unreadable_target_directory_is_row_scoped(tmp_path, capsys, monkeypatch):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY)
    make_ledger(tmp_path, root, OTHER)
    write_status(root, OTHER)
    blocked = root / KEY
    lstat = Path.lstat

    def refuse(self, *args, **kwargs):
        if self == blocked or blocked in self.parents:
            raise PermissionError(13, "Permission denied", str(self))
        return lstat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", refuse)
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    document = json.loads(out)
    assert (row(document)["state"], row(document)["error_code"]) == (
        "state_invalid", "unreadable_ledger")
    assert row(document, OTHER)["state"] == "ok"
    assert code == 2 and str(tmp_path) not in err


def test_unreadable_status_or_scope_is_row_scoped(tmp_path, monkeypatch, blocked_name):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY)
    make_ledger(tmp_path, root, OTHER)
    for key in (KEY, OTHER):
        write_status(root, key)
    write(root / KEY / "cycles/cycle-000001/issue-scope.json", issue_scope())
    blocked = root / KEY / blocked_name
    lstat = Path.lstat

    def refuse(self, *args, **kwargs):
        if self == blocked or blocked in self.parents:
            raise PermissionError(13, "Permission denied", str(self))
        return lstat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", refuse)
    document, code = export(root)
    current = row(document)
    if blocked_name == "status.json":
        assert (current["state"], current["error_code"]) == ("state_invalid", "unreadable_status")
    else:
        assert current["state"] == "ok"
        assert current["stage1_inventory_status"]["issues"]["state"] == "invalid"
        assert f"frozen_scope_invalid:{progress.run_key('run-one')}/{KEY}" in document["warnings"]
    assert row(document, OTHER)["state"] == "ok"
    assert code == 2


test_unreadable_status_or_scope_is_row_scoped = pytest.mark.parametrize(
    "blocked_name", ("status.json", "cycles"))(test_unreadable_status_or_scope_is_row_scoped)


def test_out_of_range_times_are_input_errors_not_tracebacks(tmp_path, capsys):
    root = clean(tmp_path)
    with pytest.raises(cs.ExportInputError):
        export(root, now="0001-01-01T00:00:00+01:00")
    code, out, err = run_cli(capsys, "--runtime", root, "--now", "0001-01-01T00:00:00+01:00")
    assert (code, out) == (1, "") and "range" in err
    write(root / "heartbeat.json", {"updated_at": "9999-12-31T23:59:59-01:00", "running": True})
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert (code, out) == (1, "") and "heartbeat" in err


def test_error_messages_carry_no_paths_or_config_keys(tmp_path, capsys):
    root = clean(tmp_path)
    config = json.loads((root / "config.json").read_text())
    unknown = make_runtime(tmp_path, "unknown-key")
    write(unknown / "config.json", {**config, "run_id": "unknown-key", "targets": [
        {**config["targets"][0], "repository_key": "privatekeyxyz"}]})
    spoofed = make_runtime(tmp_path, "spoofed")
    write(spoofed / "config.json", {**config, "run_id": "spoofed", "targets": [
        {**config["targets"][0], "github_repository": "CultureBotAI/NotTraitMech"}]})
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the output directory should be")
    for args in (("--runtime", unknown), ("--runtime", spoofed),
                 ("--runtime", root, "--manifest", tmp_path / "missing" / "fleet.yaml"),
                 ("--runtime", root, "--output", blocker / "status.json")):
        code, out, err = run_cli(capsys, *args, "--now", NOW)
        assert (code, out) == (1, ""), args
        assert err.startswith("error: ") and str(tmp_path) not in err, err
        assert "privatekeyxyz" not in err and KEY not in err, err
    code, out, err = run_cli(capsys, "--runtime", tmp_path / "missing-runtime", "--now", NOW,
                             "--output", tmp_path / "out" / "status.json")
    assert (code, out) == (1, "") and str(tmp_path) not in err
    assert "runtime must be an existing directory" in err


def test_record_stage_key_parity_with_supervisor(tmp_path):
    triage = {"schema_version": "2.0.0", "parent_version": "2.1.0", "stage": 1,
              "stage_key": "open_issue_triage"}
    cases = [  # (cycle_versions, record without stage_key unless given)
        ({"1": "2.1.0"}, {"cycle": 1, "stage": 1, "parent_version": "2.1.0"}),
        ({"1": "2.1.0"}, {"cycle": 1, "stage": 1}),
        ({}, {"cycle": 1, "stage": 2, "parent_version": "2.0.0"}),
        ({}, {"cycle": 1, "stage": 2}),
        ({}, {"cycle": 1, "stage": 1, "goal_evidence_snapshot": triage}),
        ({"1": "1.0.0"}, {"cycle": 1, "stage": 3, "goal_evidence_snapshot": triage}),
        ({"1": "2.1.0"}, {"cycle": 1, "stage": 5, "stage_key": "record_review"}),
    ]
    for versions, record in cases:
        ledger = {"cycle_versions": versions}
        assert cs._record_stage_key(ledger, record) == supervisor.record_stage_key(ledger, record), (
            versions, record)
    # Where the history and the record disagree the supervisor trusts the history;
    # the export reports neither and fails closed.
    ledger, record = {"cycle_versions": {"1": "2.1.0"}}, {"cycle": 1, "stage": 1,
                                                          "parent_version": "1.0.0"}
    assert supervisor.record_stage_key(ledger, record) == "open_issue_triage"
    with pytest.raises(cs._RowInvalid) as conflict:
        cs._record_stage_key(ledger, record)
    assert conflict.value.code == "cycle_version_conflict"


def test_triage_closure_found_through_its_evidence_like_the_supervisor(tmp_path):
    root = make_runtime(tmp_path)
    record = closure(1, 1, evidence={**triage_evidence(2), "schema_version": "2.0.0",
                                     "parent_version": "2.1.0", "stage": 1,
                                     "stage_key": "open_issue_triage"})
    del record["parent_version"]
    ledger = make_ledger(tmp_path, root, stage=2, completed_stages=[record], cycle_versions={})
    assert supervisor.record_stage_key(ledger, record) == "open_issue_triage"
    document, _ = export(root)
    assert row(document)["stage1_budget_state"]["state"] == "consumed"


def test_runtime_manifest_pin_is_compared_by_content(tmp_path, capsys, monkeypatch):
    # The guide's configuration recipe always pins manifest_path (#1319). A pin with
    # the loaded manifest's bytes passes wherever it lives; a different file, or a
    # pin that cannot be read or is relative, is refused, and no message names it.
    root = clean(tmp_path)
    config = json.loads((root / "config.json").read_text())
    same = tmp_path / "PRIVATE_COPY" / "fleet.yaml"
    edited = tmp_path / "PRIVATE_EDITED" / "fleet.yaml"
    for path, suffix in ((same, b""), (edited, b"# a local edit\n")):
        path.parent.mkdir()
        path.write_bytes(MANIFEST.source.read_bytes() + suffix)

    def pin(value):
        write(root / "config.json", {**config, "manifest_path": value})

    for accepted in (MANIFEST.source, same):
        pin(str(accepted))
        code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
        assert code == 0 and json.loads(out)["repositories"], err
        assert export(root)[1] == 0
    pin(str(edited))
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert (code, out) == (1, "") and "--manifest" in err and "PRIVATE" not in err, err
    with pytest.raises(cs.ExportInputError):
        export(root)
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW, "--manifest", edited)
    assert code == 0 and json.loads(out)["repositories"], err
    # A relative pin depends on the supervisor's working directory; it is refused
    # even where the export's own working directory would find the same bytes.
    monkeypatch.chdir(same.parent)
    for unreadable in (str(tmp_path / "PRIVATE_FLEET.yaml"), str(same.parent), "fleet.yaml",
                       ["PRIVATE_LIST"]):
        pin(unreadable)
        code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW,
                                 "--manifest", MANIFEST.source)
        assert (code, out) == (1, ""), unreadable
        assert "cannot be read" in err and "PRIVATE" not in err and str(tmp_path) not in err, err


def test_latest_tick_is_tied_to_the_ledger_goal(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER, THIRD))
    make_ledger(tmp_path, root, KEY, stage=4, observed=LATER)
    make_ledger(tmp_path, root, OTHER, stage=4, observed=SEEN)
    make_ledger(tmp_path, root, THIRD, stage=4)
    # The ledger was saved at stage 4 before status.json was rewritten for it:
    # the older stage-3 tick is superseded and cannot hold the new goal.
    write_status(root, KEY, phase="blocked", blocker="repository_freshness", goal=(1, 3))
    # A tick for another goal that is newer than the ledger is unexplained: kept.
    write_status(root, OTHER, phase="blocked", goal=(1, 3), updated=LATER)
    write_status(root, THIRD, updated="2026-11-30T06:00:00+00:00")
    document, code = export(root)
    superseded = row(document)["status"]
    assert (superseded["latest_tick"], superseded["held"], superseded["hold_reasons"]) == (
        None, False, [])
    assert superseded["blocker_code"] != "repository_freshness_hold"
    newer = row(document, OTHER)["status"]
    assert newer["latest_tick"]["phase"] == "blocked"
    assert newer["hold_reasons"] == ["latest_tick_held_phase"]
    assert (row(document, THIRD)["state"], row(document, THIRD)["error_code"]) == (
        "state_invalid", "future_observation")
    assert code == 2
    # An older tick for the ledger's own goal whose phase disagrees with the
    # ledger's is superseded too (#1320); one that agrees is kept (#1328).
    for updated in (SEEN, LATER):
        write_status(root, KEY, phase="blocked", goal=(1, 4), updated=updated)
        status = row(export(root)[0])["status"]
        assert (status["latest_tick"], status["held"]) == (None, False), updated
    write_status(root, KEY, phase="blocked", goal=(1, 4), updated="2026-11-30T05:09:00+00:00")
    assert row(export(root)[0])["status"]["hold_reasons"] == ["latest_tick_held_phase"]


def test_requested_repository_key_without_a_row_warns_and_keeps_rows(tmp_path, capsys):
    root = clean(tmp_path, keys=(KEY, OTHER))
    manifest = fleet({OTHER: ("exclude-from-public",)})
    # A key --public excludes stays an input error: a warning would put it in the document.
    with pytest.raises(cs.ExportInputError):
        export(root, manifest=manifest, repository_keys=[OTHER], public=True)
    # An unsupervised key is reported beside the rows that exist (#1321).
    document, code = export(root, manifest=manifest, repository_keys=[KEY, THIRD])
    assert [item["repository_key"] for item in document["repositories"]] == [KEY]
    assert document["warnings"] == [f"requested_key_unsupervised:{THIRD}"]
    assert (document["complete"], code) == (True, 3)
    code, out, _ = run_cli(capsys, "--runtime", root, "--now", NOW,
                           "--repository-key", KEY, "--repository-key", THIRD)
    assert code == 3 and [item["repository_key"] for item in json.loads(out)["repositories"]] == [KEY]
    alone, code = export(root, manifest=manifest, repository_keys=[cs.CLAW_KEY])
    assert (alone["repositories"], alone["runs"], code) == ([], [], 3)
    assert alone["warnings"] == ["no_rows_selected", f"requested_key_unsupervised:{cs.CLAW_KEY}"]
    document, code = export(root, manifest=manifest, repository_keys=[OTHER])
    assert code == 0 and [item["repository_key"] for item in document["repositories"]] == [OTHER]


STRICT_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{6})?\+00:00\Z")


def _timestamps(value, key=None):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _timestamps(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from _timestamps(item, key)
    elif isinstance(value, str) and key in {"exported_at", "observed_at", "heartbeat_at",
                                            "frozen_at", "started_at", "ended_at", "evidence_at"}:
        yield value


def test_timestamps_are_emitted_in_the_one_python39_compatible_form(tmp_path):
    root = make_runtime(tmp_path, heartbeat="2026-11-30T05:05:00.25Z")
    make_ledger(tmp_path, root, stage=2, observed="2026-11-30T06:05:00.5+01:00",
                completed_stages=[closure(1, 1, stage_key="open_issue_triage",
                                          evidence=triage_evidence(2),
                                          verified_at="2026-11-30T05:01:00.123Z")])
    write_status(root, updated="2026-11-30T05:05:01.000001+00:00")
    document, _ = export(root, now="2026-11-30T05:10:00.5+00:00")
    emitted = list(_timestamps(document))
    assert len(emitted) > 10
    assert all(STRICT_TIMESTAMP.match(value) for value in emitted), emitted
    assert row(document)["observed_at"] == "2026-11-30T05:05:00.500000+00:00"
    for loose in ("2026-11-30T05:10:00Z", "2026-11-30T05:10:00.5+00:00",
                  "2026-11-30T06:10:00+01:00"):
        altered = {**copy.deepcopy(document), "exported_at": loose}
        with pytest.raises(progress.ProgressError):
            cs.validate_document(altered)


def test_legacy_stage_keys_are_inferred_from_the_1_0_0_sequence(tmp_path):
    for stage in range(1, cs.LEGACY_LEDGER_STAGE_COUNT + 1):
        root = make_runtime(tmp_path, f"legacy-{stage}")
        ledger = {"schema_version": 1, "run_id": root.name, "repository_key": KEY, "stage": stage,
                  "phase": "waiting", "last_observed_at": SEEN, "completed_stages": [],
                  "adopted_goal": None, "awaiting_goal": False, "actions": {}, "created_at": SEEN}
        save(root, KEY, ledger)
        current = row(export(root)[0])
        # The supervisor's own legacy view records no key; the inference is the
        # 1.0.0 fallback its record_stage_key and progress._stage_keys share.
        assert supervisor.workflow_stage_key(ledger) is None
        inferred = supervisor.record_stage_key(ledger, {"cycle": 1, "stage": stage})
        assert current["stage_key"] == inferred == progress._stage_keys()[stage - 1]
        assert current["mandatory_stage"] is (inferred == "record_review")
        assert {entry["applicability"] for entry in current["stage_plan"]} == {"unknown"}

def test_stage_zero_closure_predecessor_is_valid_state(tmp_path):
    # initial_stage 0 closes adopted work, and advance records that closure and
    # moves to stage 1 (#1317). The bound is the record's own stage count.
    for version in ("2.1.0", "2.0.0"):
        root = make_runtime(tmp_path, f"run-{version}")
        record = closure(1, 0, version=version)
        record["stage_key"] = None  # workflow_stage_key finds no stage 0 in the plan
        make_ledger(tmp_path, root, version=version, stage=1, completed_stages=[record])
        write_status(root)
        document, code = export(root)
        assert (row(document)["state"], row(document)["error_code"], code) == ("ok", None, 0)
        assert row(document)["closure_obligations"]["goal"] == {
            "cycle": 1, "stage": 0, "parent_version": version}
    legacy = make_runtime(tmp_path, "run-legacy")
    record = closure(1, 0, version="1.0.0")
    del record["parent_version"], record["workflow_sha256"]  # a schema_version 1 record
    save(legacy, KEY, {"schema_version": 1, "run_id": legacy.name, "repository_key": KEY,
                       "stage": 1, "phase": "waiting", "last_observed_at": SEEN,
                       "completed_stages": [record], "adopted_goal": None,
                       "awaiting_goal": False, "actions": {}, "created_at": SEEN})
    write_status(legacy)
    document, code = export(legacy)
    assert (row(document)["state"], row(document)["error_code"], code) == ("ok", None, 0)
    assert row(document)["closure_obligations"]["goal"] == {
        "cycle": 1, "stage": 0, "parent_version": "1.0.0"}
    # Past the record's own stage count is still corrupt: 1.0.0 pins six goals and
    # a schema_version 1 ledger four.
    beyond = make_runtime(tmp_path, "run-beyond", keys=(KEY, OTHER))
    make_ledger(tmp_path, beyond, KEY, version="1.0.0", stage=1, cycle=2,
                completed_stages=[closure(1, 7, version="1.0.0")])
    save(beyond, OTHER, {"schema_version": 1, "run_id": beyond.name, "repository_key": OTHER,
                         "stage": 5, "phase": "waiting", "last_observed_at": SEEN,
                         "completed_stages": [{**record, "stage": 5}], "adopted_goal": None,
                         "awaiting_goal": False, "actions": {}, "created_at": SEEN})
    document, _ = export(beyond)
    for key in (KEY, OTHER):
        assert (row(document, key)["state"], row(document, key)["error_code"]) == (
            "state_invalid", "malformed_ledger"), key


def test_symlink_loop_runtime_error_is_handled(tmp_path, capsys, monkeypatch):
    # Python 3.11 and 3.12 raise RuntimeError from resolve() on a symlink loop (#1318).
    # The venv's 3.13 does not, so that behaviour is emulated for the two loop paths.
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    make_ledger(tmp_path, root, KEY)
    write_status(root, KEY)
    looping_row = root / OTHER
    looping_row.symlink_to(looping_row)
    looping_runtime = tmp_path / "PRIVATE_LOOP"
    looping_runtime.symlink_to(looping_runtime)
    looping_manifest = tmp_path / "PRIVATE_DIR" / "fleet.yaml"
    looping_manifest.parent.mkdir()
    looping_manifest.symlink_to(looping_manifest)
    resolve = Path.resolve

    def resolve_like_python_3_12(self, strict=False):
        if self in (looping_row, looping_runtime, looping_manifest):
            raise RuntimeError(f"Symlink loop from {str(self)!r}")
        return resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", resolve_like_python_3_12)
    document, code = export(root)
    assert (row(document, OTHER)["state"], row(document, OTHER)["error_code"]) == (
        "state_invalid", "unreadable_ledger")
    assert row(document)["state"] == "ok" and code == 2
    with pytest.raises(cs.ExportInputError):
        export(looping_runtime)
    code, out, err = run_cli(capsys, "--runtime", looping_runtime, "--now", NOW)
    assert (code, out) == (1, "") and "PRIVATE" not in err and str(tmp_path) not in err, err
    # load_fleet_manifest's own resolve() catches only OSError.
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW, "--manifest", looping_manifest)
    assert (code, out, err) == (1, "", "error: fleet manifest cannot be loaded (fleet.yaml)\n")


def test_manifest_load_error_names_only_the_file(tmp_path, capsys):
    # The path scrubber stops at whitespace, so the loader's own message would leak
    # the tail of a path with spaces (#1318); the export names only the file.
    root = clean(tmp_path)
    # Malformed YAML, then parseable documents of the wrong shape.
    for index, content in enumerate((b"mechs: [PRIVATE_CONTENT\n", b"", b"- PRIVATE_A\n",
                                     b"PRIVATE_SCALAR\n", b"mechs: 5\n", b"\xff\xfe\x00PRIVATE")):
        broken = tmp_path / "Shared Drive" / f"PRIVATE project {index}" / "fleet.yaml"
        broken.parent.mkdir(parents=True)
        broken.write_bytes(content)
        code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW, "--manifest", broken)
        assert (code, out, err) == (1, "", "error: fleet manifest cannot be loaded (fleet.yaml)\n"), (
            index, err)


def test_output_guard_checks_the_resolved_path_it_writes(tmp_path, capsys):
    # #1322: "<runtime>/../elsewhere" is outside the runtime. The writer receives
    # the resolved path, so "<runtime>/missing/../.." cannot create "missing" inside.
    root = clean(tmp_path)
    before = sorted(path.relative_to(root) for path in root.rglob("*"))
    stdout = run_cli(capsys, "--runtime", root, "--now", NOW)[1]
    for spelled, written in (
        (root / ".." / "elsewhere" / "status.json", tmp_path / "elsewhere" / "status.json"),
        (root / "missing" / ".." / ".." / "out" / "status.json", tmp_path / "out" / "status.json"),
    ):
        code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW, "--output", spelled)
        assert (code, out) == (0, ""), err
        assert written.read_bytes() == stdout.encode()
    assert sorted(path.relative_to(root) for path in root.rglob("*")) == before
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW,
                             "--output", root / "missing" / ".." / "status.json")
    assert (code, out) == (1, "") and "inside a supervisor runtime" in err
    assert sorted(path.relative_to(root) for path in root.rglob("*")) == before


# --- final review of #1302 at 87736d4 (#1328, #1329, #1330, #1323) ---


def _freshness_hold(tmp_path, observed=SEEN):
    """A freshness hold in the shape the supervisor writes (SUP:2896, 2908-2909, 2922)."""
    root = make_runtime(tmp_path)
    ledger = make_ledger(tmp_path, root, stage=5, phase="blocked", observed=observed,
                         blocked_reason=FRESHNESS_REASON, completed_stages=[closure(1, 4)])
    write_status(root, phase="blocked", blocker="repository_freshness")
    return root, ledger


HELD_BY_FRESHNESS = ["held_phase", "latest_tick_held_phase", "repository_freshness_hold"]


def test_mid_sweep_ledger_save_keeps_state_revision_and_blocker(tmp_path):
    # Each sweep saves the ledger with a new last_observed_at before it rewrites
    # status.json (SUP:2908-2941). In between, the previous tick is older than the
    # observation; when it agrees with the ledger nothing has changed (#1328).
    clean_root = make_runtime(tmp_path / "clean")
    clean_ledger = make_ledger(tmp_path, clean_root, completed_stages=[closure(1, 2)])
    write_status(clean_root)
    held_root, held_ledger = _freshness_hold(tmp_path / "held")
    for root, ledger in ((clean_root, clean_ledger), (held_root, held_ledger)):
        steady, steady_code = export(root)
        save(root, KEY, {**ledger, "last_observed_at": NEXT_SEEN})
        mid, mid_code = export(root)
        assert mid["state_revision"] == steady["state_revision"]
        assert row(mid)["status"] == row(steady)["status"] and mid_code == steady_code
        assert row(mid)["observed_at"] == NEXT_SEEN
    clean_status = row(export(clean_root)[0])["status"]
    assert clean_status["latest_tick"] == {"phase": "waiting", "blocker": None, "observed_at": TICK}
    assert (clean_status["held"], export(clean_root)[1]) == (False, 0)
    held_status = row(export(held_root)[0])["status"]
    assert held_status["latest_tick"] == {"phase": "blocked", "blocker": "repository_freshness_hold",
                                          "observed_at": TICK}
    assert held_status["blocker_code"] == "repository_freshness_hold"
    assert held_status["hold_reasons"] == HELD_BY_FRESHNESS


TICK_DISAGREEMENTS = {
    "agrees": {},
    "cycle": {"cycle": 2},
    "cycle_is_bool": {"cycle": True},
    "stage": {"stage": 4},
    "phase": {"phase": "waiting"},
    "reason": {"reason": "repository freshness held: PRIVATE_OTHER_DETAIL"},
    "no_decision": {"decision": None},
}


def test_older_tick_is_dropped_only_when_it_disagrees_with_the_ledger(tmp_path, case):
    root, _ = _freshness_hold(tmp_path, observed=NEXT_SEEN)
    path = root / KEY / "status.json"
    status = json.loads(path.read_text())
    change = TICK_DISAGREEMENTS[case]
    for name in ("cycle", "stage"):
        if name in change:
            status[name] = change[name]
    if "phase" in change:
        status["phase"] = status["decision"]["phase"] = change["phase"]
    if "reason" in change:
        status["decision"]["reason"] = change["reason"]
    if "decision" in change:
        del status["decision"]
    write(path, status)
    document, _ = export(root)
    current = row(document)
    assert current["state"] == "ok"
    if case == "agrees":
        assert current["status"]["latest_tick"]["observed_at"] == TICK
        assert current["status"]["blocker_code"] == "repository_freshness_hold"
        assert current["status"]["hold_reasons"] == HELD_BY_FRESHNESS
    else:
        # Superseded (#1320): the row falls back to the ledger alone. For "reason"
        # this is the residual the guide discloses: a changed hold reason drops
        # the freshness blocker until status.json is rewritten.
        assert current["status"]["latest_tick"] is None
        assert current["status"]["blocker_code"] == "review_required"
        assert current["status"]["hold_reasons"] == ["held_phase"]


test_older_tick_is_dropped_only_when_it_disagrees_with_the_ledger = pytest.mark.parametrize(
    "case", sorted(TICK_DISAGREEMENTS))(test_older_tick_is_dropped_only_when_it_disagrees_with_the_ledger)


def test_missing_heartbeat_makes_local_cleanup_unverifiable(tmp_path):
    root = make_runtime(tmp_path, heartbeat=None)
    make_ledger(tmp_path, root, completed_stages=[closure(1, 2)])
    write_status(root)
    document, code = export(root)
    tag = progress.run_key("run-one")
    assert document["runs"][0]["supervisor"] == {
        "heartbeat_at": None, "running": None, "stop_requested": False, "observation": "missing"}
    obligations = row(document)["closure_obligations"]
    assert {item["status"] for item in obligations["remote"]} == {"verified"}
    assert {(item["status"], item["reason"]) for item in obligations["local"]} == {
        ("unknown", "host_unobserved")}
    assert sorted(document["warnings"]) == [
        f"local_cleanup_unverifiable:{tag}", f"supervisor_heartbeat_missing:{tag}"]
    assert code == 3


def test_stop_with_the_supervisor_not_running_makes_local_cleanup_unverifiable(tmp_path):
    exports = {}
    for running in (False, True):
        root = make_runtime(tmp_path / f"running-{running}", stop=True, running=running)
        make_ledger(tmp_path, root, completed_stages=[closure(1, 2)])
        write_status(root)
        exports[running] = export(root)
    stopped, code = exports[False]
    # A current heartbeat: only STOP plus "not running" makes the host unobserved.
    assert stopped["runs"][0]["supervisor"]["observation"] == "current"
    assert stopped["runs"][0]["supervisor"]["stop_requested"] is True
    assert {(item["status"], item["reason"])
            for item in row(stopped)["closure_obligations"]["local"]} == {("unknown", "host_unobserved")}
    assert f"local_cleanup_unverifiable:{progress.run_key('run-one')}" in stopped["warnings"]
    assert code == 3
    still_running, _ = exports[True]
    assert {item["status"] for item in row(still_running)["closure_obligations"]["local"]} == {
        "verified"}


def test_invalid_durability_observation_is_unknown_never_verified(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, completed_stages=[closure(1, 2)])
    write_status(root, session={"schema_version": "1.0.0", "status": "healthy"})
    document, code = export(root)
    local = row(document)["closure_obligations"]["local"]
    assert [(item["step"], item["status"], item["reason"]) for item in local] == [
        ("delete_branch.local", "verified", None), ("delete_worktree", "verified", None),
        ("checkout_ready", "verified", None), ("session_durability", "unknown", "durability_invalid")]
    assert local[3]["observed_at"] is None
    assert document["warnings"] == [f"durability_unverified:{progress.run_key('run-one')}/{KEY}"]
    assert code == 3


def test_target_without_a_verified_closure_has_only_pending_obligations(tmp_path):
    root = make_runtime(tmp_path)
    make_ledger(tmp_path, root, stage=1)
    write_status(root)
    document, code = export(root)
    obligations = row(document)["closure_obligations"]
    assert obligations["goal"] is None
    assert [(item["step"], item["status"], item["evidence_at"]) for item in obligations["remote"]] == [
        (step, "pending", None) for step in cs.REMOTE_STEPS]
    assert [(item["step"], item["status"]) for item in obligations["local"]] == [
        ("delete_branch.local", "pending"), ("delete_worktree", "pending"),
        ("checkout_ready", "pending"), ("session_durability", "verified")]
    assert row(document)["revision"]["last_verified_head"] is None
    assert code == 0


def test_pinning_revision_and_awaiting_goal_fields_follow_their_inputs(tmp_path):
    root = make_runtime(tmp_path, keys=(KEY, OTHER))
    config = json.loads((root / "config.json").read_text())
    # Every target carries workflow_profile_path; only KEY queues a next profile.
    config["targets"][0].update(workflow_next_profile_path=str(tmp_path / "PRIVATE_NEXT"),
                                workflow_parent_migration={"parent_version": "2.1.0"})
    write(root / "config.json", config)
    make_ledger(tmp_path, root, KEY, awaiting_goal=True,
                repository_freshness={"pre_goal": {"after": "c" * 40}})
    make_ledger(tmp_path, root, OTHER, version="2.0.0", baseline_head="not-a-sha",
                repository_freshness={"pre_goal": {"after": None}})
    for key in (KEY, OTHER):
        write_status(root, key)
    document, _ = export(root)
    current, older = row(document), row(document, OTHER)
    assert current["pinning"] == {"parent_version": "2.1.0", "is_current_parent": True,
                                  "pending_next_profile": True, "pending_parent_migration": True}
    assert older["pinning"] == {"parent_version": "2.0.0", "is_current_parent": False,
                                "pending_next_profile": False, "pending_parent_migration": False}
    assert (current["revision"]["repository_baseline_head"],
            current["revision"]["freshness_fetched_head"]) == ("b" * 40, "c" * 40)
    assert (older["revision"]["repository_baseline_head"],
            older["revision"]["freshness_fetched_head"]) == (None, None)
    assert (current["status"]["awaiting_goal"], older["status"]["awaiting_goal"]) == (True, False)


def test_runtime_with_a_dotdot_component_is_refused_with_an_accurate_message(tmp_path, capsys):
    root = clean(tmp_path)
    (tmp_path / "sub").mkdir()
    code, out, err = run_cli(capsys, "--runtime", tmp_path / "sub" / ".." / root.name, "--now", NOW)
    assert (code, out) == (1, "")
    assert "'..'" in err and "symlink" not in err and str(tmp_path) not in err, err
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    code, out, err = run_cli(capsys, "--runtime", alias, "--now", NOW)
    assert (code, out) == (1, "") and "symlink" in err and "'..'" not in err, err
    assert run_cli(capsys, "--runtime", root, "--now", NOW)[0] == 0


# How deep the JSON decoder, the encoder and copy.deepcopy can go differs by
# Python version (3.11 encodes 2000 levels no deeper than its recursion limit;
# 3.14 decodes 100 000). The RecursionError is therefore injected where the code
# under test must catch it, and real-depth inputs are built so that every
# version's outcome is the same row state (#1336).
TOO_DEEP = "PRIVATE_TOO_DEEP"


def decoder_recursion_on(monkeypatch, sentinel=TOO_DEEP):
    """Make read_json's decoder raise RecursionError on an object holding ``sentinel``."""
    unique_pairs = progress._unique_pairs

    def pairs(items):
        if any(key == sentinel for key, _ in items):
            raise RecursionError("maximum recursion depth exceeded while decoding a JSON object")
        return unique_pairs(items)

    monkeypatch.setattr(progress, "_unique_pairs", pairs)


def nested_status(root, key, depth):
    """A status.json with its identity whose updated_at is ``depth`` lists deep.

    Whether a decoder accepts that depth or not, the row is unreadable_status: a
    decoder (or read_json's re-encode) that gives up raises RecursionError, and
    one that succeeds yields an updated_at that is not a timestamp. The identity
    is right, so a version whose decoder succeeds cannot report identity_mismatch.
    """
    (root / key / "status.json").write_text(
        '{"run_id": "%s", "repository_key": "%s", "updated_at": %s"%s"%s}'
        % (root.name, key, "[" * depth, TICK, "]" * depth))


def test_deeply_nested_runtime_json_is_an_error_not_a_traceback(tmp_path, capsys, monkeypatch):
    root = clean(tmp_path, keys=(KEY, OTHER))
    good_config = (root / "config.json").read_text()
    status = json.loads((root / KEY / "status.json").read_text())
    write(root / KEY / "status.json", {**status, TOO_DEEP: True})
    decoder_recursion_on(monkeypatch)
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    document = json.loads(out)
    assert (row(document)["state"], row(document)["error_code"]) == ("state_invalid", "unreadable_status")
    assert row(document, OTHER)["state"] == "ok"
    assert (code, err) == (2, "")
    config = json.loads(good_config)
    write(root / "config.json", {**config, TOO_DEEP: True})
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert (code, out) == (1, "")
    assert err == "error: cannot read valid progress input (config.json)\n", err
    # Real depth: a top-level array is refused with this message whether or not
    # the decoder accepts the depth ("source must be a JSON object" is re-raised
    # as the same read error).
    monkeypatch.undo()
    depth = 100_000
    (root / "config.json").write_text("[" * depth + "]" * depth)
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert (code, out) == (1, "")
    assert err == "error: cannot read valid progress input (config.json)\n", err


def test_nested_status_is_unreadable_whether_or_not_the_decoder_accepts_its_depth(
        tmp_path, capsys, depth):
    # 3 is accepted by every decoder, as 100 000 is by Python 3.14's; on 3.11-3.13
    # the decoder gives up at 100 000. The row is the same either way (#1336).
    root = clean(tmp_path, keys=(KEY, OTHER))
    nested_status(root, KEY, depth)
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    document = json.loads(out)
    assert (row(document)["state"], row(document)["error_code"]) == ("state_invalid", "unreadable_status")
    assert row(document, OTHER)["state"] == "ok"
    assert (code, err) == (2, "")


test_nested_status_is_unreadable_whether_or_not_the_decoder_accepts_its_depth = pytest.mark.parametrize(
    "depth", [3, 100_000])(test_nested_status_is_unreadable_whether_or_not_the_decoder_accepts_its_depth)


def test_json_too_deep_to_process_is_row_scoped(tmp_path, monkeypatch):
    # Nesting the decoder accepts can still exceed the interpreter's recursion
    # limit later, in a digest or copy of the pinned workflow (#1323). Which step
    # gives up first depends on the Python version, so the error is injected into
    # the portable digest of one row's workflow (#1336).
    root = clean(tmp_path, keys=(KEY, OTHER))
    portable = cs.portable_effective_digest

    def too_deep(effective):
        if effective.get("repository_key") == KEY:
            raise RecursionError("maximum recursion depth exceeded")
        return portable(effective)

    monkeypatch.setattr(cs, "portable_effective_digest", too_deep)
    document, code = export(root)
    assert (row(document)["state"], row(document)["error_code"]) == ("state_invalid", "malformed_ledger")
    assert row(document, OTHER)["state"] == "ok"
    assert code == 2


def test_real_deeply_nested_workflow_is_row_scoped_on_every_python(tmp_path):
    # The ledger text and its pin are built by hand: building or pinning 2000
    # levels with json.dumps raises RecursionError on Python 3.11 (#1336). The
    # pin is the SHA-256 of the supervisor's canonical JSON with the nesting
    # spliced in, so the row gets past the pin check wherever the decoder accepts
    # the depth and fails in the deep digest or copy (#1323, #1339). Python 3.11
    # refuses it earlier, in read_json; both are row-scoped.
    root = clean(tmp_path, keys=(KEY, OTHER))
    ledger = json.loads((root / KEY / "ledger.json").read_text())
    ledger["workflow"]["effective"]["nested"] = TOO_DEEP
    depth = 2000
    nested = '{"n": ' * depth + "1" + "}" * depth
    canonical = json.dumps(ledger["workflow"]["effective"], sort_keys=True)  # progress.digest's form
    ledger["workflow"]["sha256"] = hashlib.sha256(
        canonical.replace(f'"{TOO_DEEP}"', nested).encode()).hexdigest()
    (root / KEY / "ledger.json").write_text(json.dumps(ledger).replace(f'"{TOO_DEEP}"', nested))
    document, code = export(root)
    assert row(document)["state"] == "state_invalid"
    assert row(document)["error_code"] in {"unreadable_ledger", "malformed_ledger"}
    assert row(document, OTHER)["state"] == "ok"
    assert code == 2


# --- follow-ups of #1302 (#1324, #1325, #1326, #1333, #1334, #1335) ---


def pin_manifest(root, value):
    config = json.loads((root / "config.json").read_text())
    write(root / "config.json", {**config, "manifest_path": value})


def manifest_copy(path, suffix=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(MANIFEST.source.read_bytes() + suffix)
    return path


def manifest_with_limit(path, limit):
    data = yaml.safe_load(MANIFEST.source.read_bytes())
    data["mechs"][KEY]["open_pr_limit"] = limit
    path.write_bytes(yaml.safe_dump(data, sort_keys=False).encode())
    return path


def record_default(root, manifest):
    heartbeat = root / "heartbeat.json"
    write(heartbeat, {**json.loads(heartbeat.read_text()), "run_id": root.name,
                      "fleet_manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()})


def test_replaced_default_cannot_mask_the_supervisors_different_limit(tmp_path, capsys, monkeypatch):
    unpinned = clean(tmp_path)
    pinned = clean(tmp_path, name="run-two")
    default = manifest_with_limit(tmp_path / "PRIVATE_DEFAULT.yaml", 25)
    other = manifest_with_limit(tmp_path / "PRIVATE_OTHER.yaml", 37)
    monkeypatch.setenv("KG_MICROBE_FLEET_MANIFEST", str(default))
    record_default(unpinned, default)
    pin_manifest(pinned, str(other))
    default.write_bytes(other.read_bytes())

    code, out, err = run_cli(capsys, "--runtime", pinned, "--runtime", unpinned, "--manifest", other,
                             "--now", NOW)
    assert (code, out) == (1, ""), err
    assert "default" in err and "KG_MICROBE_FLEET_MANIFEST" in err and "export them separately" in err
    assert "PRIVATE" not in err


def test_recorded_default_matches_pin_across_export_directories(tmp_path, capsys, monkeypatch):
    unpinned = clean(tmp_path)
    pinned = clean(tmp_path, name="run-two")
    supervisor_dir = tmp_path / "supervisor"
    export_dir = tmp_path / "export"
    supervisor_dir.mkdir()
    export_dir.mkdir()
    source = manifest_with_limit(supervisor_dir / "fleet.yaml", 25)
    pin = tmp_path / "PRIVATE_PIN.yaml"
    pin.write_bytes(source.read_bytes())
    pin_manifest(pinned, str(pin))
    monkeypatch.setenv("KG_MICROBE_FLEET_MANIFEST", "fleet.yaml")
    monkeypatch.chdir(supervisor_dir)
    record_default(unpinned, source)
    manifest_with_limit(export_dir / "fleet.yaml", 37)
    monkeypatch.chdir(export_dir)

    code, out, err = run_cli(capsys, "--runtime", pinned, "--runtime", unpinned, "--manifest", pin,
                             "--now", NOW)
    assert code == 0, err
    assert [item["open_pr_limit"]["value"] for item in json.loads(out)["repositories"]] == [25, 25]
    assert "fleet_manifest_sha256" not in out and "PRIVATE" not in out


def test_legacy_default_can_export_alone_but_cannot_prove_a_mixed_limit(tmp_path, capsys, monkeypatch):
    legacy = clean(tmp_path)
    pinned = clean(tmp_path, name="run-two")
    source = manifest_with_limit(tmp_path / "PRIVATE_DEFAULT.yaml", 37)
    pin_manifest(pinned, str(source))
    monkeypatch.setenv("KG_MICROBE_FLEET_MANIFEST", str(source))

    code, out, err = run_cli(capsys, "--runtime", legacy, "--now", NOW)
    assert code == 0 and row(json.loads(out))["open_pr_limit"]["value"] == 37, err
    code, out, err = run_cli(capsys, "--runtime", pinned, "--runtime", legacy, "--manifest", source,
                             "--now", NOW)
    assert (code, out) == (1, ""), err
    assert "recorded" in err and "export" in err and "separately" in err and "PRIVATE" not in err


@pytest.mark.parametrize("field,value", [
    ("run_id", "PRIVATE_OTHER_RUN"), ("fleet_manifest_sha256", "PRIVATE_INVALID_DIGEST"),
])
def test_mixed_export_refuses_unbound_or_invalid_manifest_evidence(tmp_path, capsys, field, value):
    unpinned = clean(tmp_path)
    pinned = clean(tmp_path, name="run-two")
    pin_manifest(pinned, str(MANIFEST.source))
    record_default(unpinned, MANIFEST.source)
    heartbeat = unpinned / "heartbeat.json"
    write(heartbeat, {**json.loads(heartbeat.read_text()), field: value})

    code, out, err = run_cli(capsys, "--runtime", pinned, "--runtime", unpinned, "--now", NOW)
    assert (code, out) == (1, "") and "PRIVATE" not in err, err


def test_manifest_pin_matches_parsed_bytes_after_source_replacement(tmp_path):
    root = clean(tmp_path)
    source = manifest_with_limit(tmp_path / "fleet.yaml", 37)
    # A digest of newline-normalized text would lose the CRs.
    original = source.read_bytes().replace(b"\n", b"\r\n")
    source.write_bytes(original)
    loaded = load_fleet_manifest(source)
    assert loaded.get(KEY).open_pr_limit == 37
    manifest_with_limit(tmp_path / "replacement.yaml", 73).replace(source)
    pin_manifest(root, str(source))
    assert load_fleet_manifest(source) is loaded
    with pytest.raises(cs.ExportInputError, match="bytes differ"):
        export(root, manifest=loaded)
    # A separate copy of the original bytes still proves the cached limit.
    copy_path = tmp_path / "original.yaml"
    copy_path.write_bytes(original)
    pin_manifest(root, str(copy_path))
    document, code = export(root, manifest=loaded)
    assert code == 0 and row(document)["open_pr_limit"]["value"] == 37


def test_pinned_export_requires_a_digest_from_the_loader(tmp_path):
    root = clean(tmp_path)
    pin_manifest(root, str(MANIFEST.source))
    # A constructed manifest can name the right file but contain different limits.
    with pytest.raises(cs.ExportInputError, match="digest"):
        export(root, manifest=fleet({}, {KEY: 37}))


def test_runtimes_pinning_different_manifests_are_told_to_export_separately(tmp_path, capsys):
    one = clean(tmp_path / "one")
    two = make_runtime(tmp_path / "two", name="run-two")
    make_ledger(tmp_path, two)
    write_status(two)
    first = manifest_copy(tmp_path / "PRIVATE_FIRST" / "fleet.yaml")
    second = manifest_copy(tmp_path / "PRIVATE_SECOND" / "fleet.yaml", b"# a local edit\n")
    pin_manifest(one, str(first))
    pin_manifest(two, str(second))
    # Neither the default manifest nor either pinned file satisfies both (#1324).
    for manifest in ((), ("--manifest", first), ("--manifest", second)):
        code, out, err = run_cli(capsys, "--runtime", one, "--runtime", two, "--now", NOW, *manifest)
        assert (code, out) == (1, ""), err
        assert "export them separately" in err and "PRIVATE" not in err, err
        assert "pin fleet manifests with different bytes" in err and "default" not in err, err
    for root, manifest in ((one, first), (two, second)):
        code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW, "--manifest", manifest)
        assert code == 0 and json.loads(out)["repositories"], err
    # One mismatched pin keeps the --manifest advice; equal bytes at two paths pass.
    code, out, err = run_cli(capsys, "--runtime", two, "--now", NOW)
    assert code == 1 and "--manifest" in err and "separately" not in err, err
    pin_manifest(two, str(manifest_copy(tmp_path / "PRIVATE_THIRD" / "fleet.yaml")))
    code, out, err = run_cli(capsys, "--runtime", one, "--runtime", two, "--now", NOW)
    assert code == 0 and len(json.loads(out)["repositories"]) == 2, err


def test_home_relative_manifest_pin_is_expanded_like_the_fleet_loader(tmp_path, capsys, monkeypatch):
    root = clean(tmp_path)
    home = tmp_path / "PRIVATE_HOME"
    manifest_copy(home / "fleet.yaml")
    manifest_copy(home / "edited.yaml", b"# a local edit\n")
    monkeypatch.setenv("HOME", str(home))
    # The supervisor reads the pin through load_fleet_manifest, which expands "~"
    # (#1325): the same bytes pass, other bytes are compared and refused.
    assert load_fleet_manifest(Path("~/fleet.yaml")).source == (home / "fleet.yaml").resolve()
    pin_manifest(root, "~/fleet.yaml")
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert code == 0 and json.loads(out)["repositories"], err
    pin_manifest(root, "~/edited.yaml")
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert (code, out) == (1, "") and "bytes differ" in err and "PRIVATE" not in err, err
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW, "--manifest", home / "edited.yaml")
    assert code == 0, err
    # A home that cannot be determined is an unreadable pin, never a traceback.
    pin_manifest(root, "~PRIVATE_NO_SUCH_USER_1325/fleet.yaml")
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert (code, out) == (1, "") and "cannot be read" in err and "PRIVATE" not in err, err


def test_manifest_hash_is_chunked_and_capped(tmp_path, capsys, monkeypatch):
    data = bytes(range(256)) * (3 * cs.HASH_CHUNK_BYTES // 256) + b"tail"
    path = tmp_path / "PRIVATE_LARGE.bin"
    path.write_bytes(data)
    sizes = []
    real_read = os.read

    def recording(descriptor, size):
        sizes.append(size)
        return real_read(descriptor, size)

    monkeypatch.setattr(cs.os, "read", recording)
    try:
        assert cs._file_sha256(path) == hashlib.sha256(data).hexdigest()
    finally:
        monkeypatch.undo()
    # Three full chunks, the tail and end of file: never one read of the whole file (#1340).
    assert sizes == [cs.HASH_CHUNK_BYTES] * 5
    # A file that grows after fstat is refused by the read loop itself, which
    # stops reading at the chunk that passes the cap (#1340, #1350).
    real_fstat = os.fstat

    def shrunk(descriptor):
        info = real_fstat(descriptor)
        return SimpleNamespace(st_mode=info.st_mode, st_size=0)

    sizes.clear()
    monkeypatch.setattr(cs, "MAX_MANIFEST_BYTES", cs.HASH_CHUNK_BYTES)
    monkeypatch.setattr(cs.os, "fstat", shrunk)
    monkeypatch.setattr(cs.os, "read", recording)
    try:
        with pytest.raises(OSError, match="manifest size limit"):
            cs._file_sha256(path)
    finally:
        monkeypatch.undo()
    assert sizes == [cs.HASH_CHUNK_BYTES] * 2
    # The cap is inclusive; one byte over refuses the pin as unreadable (#1326).
    root = clean(tmp_path)
    pin_manifest(root, str(MANIFEST.source))
    size = MANIFEST.source.stat().st_size
    monkeypatch.setattr(cs, "MAX_MANIFEST_BYTES", size)
    assert run_cli(capsys, "--runtime", root, "--now", NOW)[0] == 0
    monkeypatch.setattr(cs, "MAX_MANIFEST_BYTES", size - 1)
    code, out, err = run_cli(capsys, "--runtime", root, "--now", NOW)
    assert (code, out) == (1, "") and "cannot be read" in err, err
    # A file fstat already shows to be too large is refused before any read.
    sizes.clear()
    monkeypatch.setattr(cs.os, "read", recording)
    with pytest.raises(OSError, match="manifest size limit"):
        cs._file_sha256(path)
    assert sizes == []


def test_manifest_hash_closes_the_descriptor_of_a_directory(tmp_path, monkeypatch):
    # Opens and closes are recorded while _file_sha256 runs, so a reused
    # descriptor number cannot pass or fail the test (#1344).
    opened, closed = [], []
    real_open, real_close = os.open, os.close

    def recording_open(path, flags, *args, **kwargs):
        descriptor = real_open(path, flags, *args, **kwargs)
        opened.append(descriptor)
        return descriptor

    def recording_close(descriptor):
        closed.append(descriptor)
        real_close(descriptor)

    monkeypatch.setattr(cs.os, "open", recording_open)
    monkeypatch.setattr(cs.os, "close", recording_close)
    try:
        with pytest.raises(OSError):
            cs._file_sha256(tmp_path)
    finally:
        monkeypatch.undo()
        for descriptor in opened:
            if descriptor not in closed:  # leaked: close only what was opened here
                real_close(descriptor)
    assert len(opened) == 1
    assert closed == opened  # closed by _file_sha256 (#1334)


BUSY_SCREEN = "PRIVATE_OUTPUT\n\n  thinking...  (esc to interrupt)\n"


def test_agent_busy_derives_from_the_supervisor_decision(tmp_path):
    # The supervisor's decide() readiness check records its reason verbatim:
    # terminal_busy_reason's text, or "native execution is " + the native
    # execution state (observe(), SUP:2391-2394). The ledger saves that reason
    # as blocked_reason (SUP:2908-2909). Only these whole reasons are agent_busy.
    busy = supervisor.terminal_busy_reason(BUSY_SCREEN)
    assert busy is not None and supervisor.terminal_busy_reason("PRIVATE_OUTPUT\n> \n") is None
    # The other reason is composed in observe(); its parts are read from the code,
    # not from comments: the supervisor's "native execution is " + execution, and
    # "busy" among the states mech_session_native assigns (#1345). The check is
    # deliberately literal: if that line is rewritten (an f-string, say), update
    # this test and AGENT_BUSY_REASONS together (#1351).
    scripts = Path(__file__).parents[1] / "scripts"
    composed = {(node.left.value, node.right.id)
                for node in ast.walk(ast.parse((scripts / "mech_session_supervisor.py").read_text()))
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
                and isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Name)}
    assert ("native execution is ", "execution") in composed
    states = {constant.value
              for node in ast.walk(ast.parse((scripts / "mech_session_native.py").read_text()))
              if isinstance(node, ast.Assign) and any(
                  isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                  and target.slice.value == "native_execution_state" for target in node.targets)
              for constant in ast.walk(node.value)
              if isinstance(constant, ast.Constant) and isinstance(constant.value, str)}
    assert {"busy", "unknown"} <= states
    assert progress.AGENT_BUSY_REASONS == {busy, "native execution is " + "busy"}
    cases = {
        "terminal": (busy, "agent_busy"),
        "native": ("native execution is " + "busy", "agent_busy"),
        "native_unknown": ("native execution is " + "unknown", "none"),
        "composer": ("no-empty-composer", "composer_unavailable"),
        # A reason that merely contains a busy phrase is not one the supervisor wrote.
        "free_text": ("PRIVATE summary: native execution is busy elsewhere", "none"),
    }
    keys = (KEY, OTHER, THIRD, FOURTH, next(key for key in MANIFEST.keys
                                            if key not in {KEY, OTHER, THIRD, FOURTH}))
    root = make_runtime(tmp_path, keys=keys)
    for key, (reason, _) in zip(keys, cases.values()):
        ledger = make_ledger(tmp_path, root, key)
        decision = supervisor.decide(ledger, {"ready": False, "readiness_reason": reason})
        assert decision == {"phase": "waiting", "reason": reason}
        save(root, key, {**ledger, "phase": decision["phase"], "blocked_reason": decision["reason"]})
        write_status(root, key, phase=decision["phase"])
    document, _ = export(root)
    for key, (name, (reason, expected)) in zip(keys, cases.items()):
        assert row(document, key)["status"]["blocker_code"] == expected, name
        assert progress._blocker(reason, "waiting") == expected, name


NEXT_TICK = "2026-11-30T05:06:15+00:00"  # the next sweep's status.json write, after NEXT_SEEN
REASON_CHANGES = {
    # phase: (reason at one sweep, reason at the next), mapping to one blocker_code
    "waiting": ("native execution is unknown", "PRIVATE_READINESS_REASON"),
    "requires_intervention": ("agent reports blocked: PRIVATE_SUMMARY_A",
                              "agent reports blocked: PRIVATE_SUMMARY_B"),
    "unavailable": ("PRIVATE_OBSERVATION_ERROR_A", "PRIVATE_OBSERVATION_ERROR_B"),
}


def test_changed_reason_without_a_blocker_keeps_one_revision(tmp_path, phase):
    # Sweep 1 wrote reason A; sweep 2 saves the ledger with reason B and only then
    # rewrites status.json. A tick without a blocker carries nothing the ledger
    # contradicts, so the revision stays A/A/A through the window (#1335).
    first, second = REASON_CHANGES[phase]
    root = make_runtime(tmp_path)
    ledger = make_ledger(tmp_path, root, phase=phase, blocked_reason=first)
    write_status(root, phase=phase)
    steady, steady_code = export(root)
    save(root, KEY, {**ledger, "last_observed_at": NEXT_SEEN, "blocked_reason": second})
    mid, mid_code = export(root)
    write_status(root, phase=phase, updated=NEXT_TICK)
    after, after_code = export(root)
    assert steady["state_revision"] == mid["state_revision"] == after["state_revision"]
    assert steady_code == mid_code == after_code
    assert row(mid)["status"]["latest_tick"] == {"phase": phase, "blocker": None, "observed_at": TICK}
    assert row(after)["status"]["latest_tick"]["observed_at"] == NEXT_TICK


test_changed_reason_without_a_blocker_keeps_one_revision = pytest.mark.parametrize(
    "phase", sorted(REASON_CHANGES))(test_changed_reason_without_a_blocker_keeps_one_revision)
