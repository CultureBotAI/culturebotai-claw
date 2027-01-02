"""Offline regression coverage for session identity, delivery, and closure gates."""
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

SPEC = importlib.util.spec_from_file_location(
    "mech_session_supervisor", Path(__file__).parents[1] / "scripts/mech_session_supervisor.py")
supervisor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(supervisor)

HEAD = "a" * 40
MERGE = "b" * 40
FIX = "c" * 40
GOAL = {"conversation_id": "conversation-one", "started_at": "2026-10-19T10:00:00+00:00", "start_step_index": 12}


@pytest.fixture
def setup(tmp_path):
    repo = tmp_path / "TraitMech"
    skill = repo / ".claude/skills/example/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Example canonical skill\n")
    runtime = tmp_path / "workspace/run"
    runtime.mkdir(parents=True)
    workflow = runtime / "instructions.md"
    workflow.write_text("Finish the current goal and write the closure receipt.\n")
    target = {"repository_key": "traitmech", "root": str(repo), "github_repository": "CultureBotAI/TraitMech",
              "native_session_id": "conversation-one", "pid": 1234, "tty": "/dev/ttys030",
              "process_identity": "1234 ttys030 Mon Oct 19 10:00:00 2026 agy",
              "workflow_prompt_path": str(workflow), "initial_stage": 1, "default_branch": "main",
              "initial_goal_identity": dict(GOAL),
              "stages": [{"stage": stage, "goal_text": f"Complete stage {stage}", "skill_paths": [str(skill)]}
                         for stage in range(1, 5)]}
    config = {"run_id": "run-one", "runtime_dir": str(runtime), "targets": [target],
              "input_lock_dir": str(tmp_path / "locks"), "native_reader_path": "/unused/native.py",
              "notifier_path": "/unused/notifier.py", "history_path": str(tmp_path / "history.jsonl")}
    ledger = supervisor.new_ledger(config, target)
    ledger.update(adopted_goal=copy.deepcopy(GOAL), baseline_status="", baseline_head=HEAD)
    observation = {"ready": True, "observed_at": supervisor.now(), "goal_identity": copy.deepcopy(GOAL),
                   "goal_state": "completed", "native": {"conversation_id": GOAL["conversation_id"], "last_step": {"index": 12},
                       "current_goal": {**GOAL, "state": "completed", "goal_text": "original goal"}},
                   "tab": {"window": 1, "tab": 1, "tty": target["tty"], "screen": "idle screen"}}
    artifact = repo / "review.txt"
    artifact.write_text("Review, coverage and test evidence for the fixed fixture.\n")
    evidence = {"artifact": str(artifact), "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}
    receipt = {"schema_version": 1, "run_id": config["run_id"], "repository_key": target["repository_key"],
               "stage": 1, "goal_identity": copy.deepcopy(GOAL), "goal_complete": True, "status": "completed",
               "coverage": dict(evidence), "validation": [{**evidence, "command": "pytest", "status": "passed", "head_sha": HEAD}],
               "review": {**evidence, "status": "complete", "head_sha": HEAD, "remaining_findings": 0},
               "issues": [{"number": 23, "disposition": "addressed", "fix_commit_sha": FIX}],
               "pr": {"number": 42, "head_sha": HEAD, "branch": "curation/current", "base": "main"},
               "cleanup": {"remote_branch_deleted": True, "local_branch_deleted": True, "checkout_ready": True}}
    return SimpleNamespace(repo=repo, runtime=runtime, target=target, config=config,
                           ledger=ledger, observation=observation, receipt=receipt)


class GitHubFixture:
    """Every command is enumerated; unexpected mutation commands fail the test."""
    def __init__(self):
        self.calls = []
        self.dirty = ""
        self.branch = "main"
        self.head = HEAD
        self.remote_code = 2
        self.local_code = 1
        self.ancestor_code = 0
        self.open_prs = []
        self.rules = []
        self.branch_state = {"protected": True}
        self.issue = {"state": "closed"}
        self.checks = [{"name": "tests", "state": "SUCCESS", "bucket": "pass"}]
        self.commits = [[{"sha": HEAD}, {"sha": FIX}]]
        self.pr = {"merged": True, "merged_at": "2026-10-19T12:00:00Z", "merge_commit_sha": MERGE,
                   "base": {"ref": "main", "repo": {"full_name": "CultureBotAI/TraitMech"}},
                   "head": {"ref": "curation/current", "sha": HEAD, "repo": {"full_name": "CultureBotAI/TraitMech"}}}

    def __call__(self, args, **kwargs):
        self.calls.append(args)
        code = 0
        if args[0] == "git":
            command = args[3:]
            if command == ["remote", "get-url", "origin"]:
                out = "https://github.com/CultureBotAI/TraitMech.git\n"
            elif command[:1] == ["status"]:
                out = self.dirty
            elif command[:1] == ["symbolic-ref"]:
                out = self.branch
            elif command == ["rev-parse", "HEAD"]:
                out = self.head
            elif command[:1] == ["ls-remote"]:
                out, code = "", self.remote_code
            elif command[:1] == ["show-ref"]:
                out, code = "", self.local_code
            elif command[:1] == ["merge-base"]:
                out, code = "", self.ancestor_code
            else:
                raise AssertionError(args)
        elif args[:3] == ["gh", "pr", "checks"]:
            out = json.dumps(self.checks)
        elif args[:3] == ["gh", "pr", "list"]:
            assert "--head" not in args, "feature PRs must not be excluded from a no-change inventory"
            out = json.dumps(self.open_prs)
        elif args[:2] == ["gh", "api"]:
            endpoint = args[-1]
            if endpoint.endswith("/pulls/42"):
                out = json.dumps(self.pr)
            elif "/commits?" in endpoint:
                out = json.dumps(self.commits)
            elif endpoint.endswith("/issues/23"):
                out = json.dumps(self.issue)
            elif "/rules/branches/" in endpoint:
                out = json.dumps(self.rules)
            elif "/branches/" in endpoint:
                out = json.dumps(self.branch_state)
            else:
                raise AssertionError(args)
        else:
            raise AssertionError(args)
        return SimpleNamespace(stdout=out, stderr="", returncode=code)


@pytest.mark.parametrize("command_name", ["node", "/opt/codex/bin/codex"])
def test_codex_mechs_pane_never_reaches_native_reader_or_send(setup, monkeypatch, command_name):
    terminal = supervisor.import_file(
        Path(__file__).parents[1] / "scripts/mech_session_terminal.py", "codex_boundary_terminal")
    identity = setup.target["process_identity"].removesuffix("agy") + command_name
    setup.target["process_identity"] = identity

    def read_identity(args, **_kwargs):
        assert args == ["/bin/ps", "-p", str(setup.target["pid"]),
                        "-o", "pid=,tty=,lstart=,comm="]
        return identity

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Codex pane reached a native reader, terminal snapshot, or send")

    monkeypatch.setattr(terminal, "command", read_identity)
    monkeypatch.setattr(terminal, "jxa", forbidden)
    instance = supervisor.Supervisor(setup.config, native=SimpleNamespace(inspect=forbidden),
                                     notifier=terminal, runner=forbidden)
    observed = instance.observe(setup.target, fresh=True, allow_redraw=True)
    assert observed["ready"] is False
    assert observed["error"] == "process/start/TTY identity changed"
    result = instance.dispatch(setup.target, setup.ledger,
                               {"action": "finalize", "action_id": "must-not-send"})
    assert result["state"] == "not-sent"
    assert setup.ledger["actions"] == {}


def test_goal_identity_survives_amended_text(setup):
    native = setup.observation["native"]
    before = supervisor.goal_identity(native)
    native["current_goal"]["goal_text"] += " appended guidance"
    assert supervisor.goal_identity(native) == before == GOAL


def test_goal_messages_register_every_pr_without_granting_completion(setup):
    decision = {"action": "finalize", "action_id": "example"}
    message = supervisor.message_for(setup.target, setup.ledger, decision, setup.runtime / "traitmech")
    assert "including follow-up PRs" in message
    assert "-m kg_microbe_progress.prs register" in message
    assert "--number NUMBER" in message
    assert "does not complete a goal" in message


def test_default_helpers_are_committed_siblings_and_overrides_remain_supported(setup, monkeypatch):
    monkeypatch.setattr(supervisor, "ROOT", setup.runtime.parents[1])
    config = copy.deepcopy(setup.config)
    del config["native_reader_path"]
    del config["notifier_path"]
    validated = supervisor.validate_config(config, resolve_repositories=False)
    assert validated["native_reader_path"] == str(supervisor.ROOT / "scripts/mech_session_native.py")
    assert validated["notifier_path"] == str(supervisor.ROOT / "scripts/mech_session_terminal.py")
    explicit = supervisor.validate_config(copy.deepcopy(setup.config), resolve_repositories=False)
    assert explicit["native_reader_path"] == setup.config["native_reader_path"]
    assert explicit["notifier_path"] == setup.config["notifier_path"]


@pytest.mark.parametrize("screen", [
    "border\n>\nborder\n  ● [22:33:51] git push running\nGemini high\n" + "\n" * 20,
    "border\n>\nborder\nGemini · 1 task(s) · /tasks\n" + "\n" * 15,
    "▸ queued text (alt+m to send immediately)\nborder\n>\nborder\nGemini\n",
    "border\n>\nborder\nPress up to edit queued messages Gemini\n",
    "border\n>\nborder\nGemini · background tasks: 2\n",
])
def test_background_and_queued_states_block_even_with_trailing_blank_rows(screen):
    assert supervisor.terminal_busy_reason(screen)


def test_empty_normal_footer_is_not_busy():
    assert supervisor.terminal_busy_reason("border\n>\nborder\n? for shortcuts Gemini high\n\n") is None


@pytest.mark.parametrize("historical_text", [
    "○ Thought for 16.6s (Realizing Queued Message Timing)",
    "○ Thought for 9s (Reviewing queued tasks)",
    "  The messages queued earlier have all finished.",
    "  The 2 tasks queued earlier have finished.",
    "○ Thought for 3s (Reviewing 2 messages queued earlier)",
    "  Queued messages: 3 were processed successfully.",
])
def test_completed_queue_prose_does_not_make_idle_composer_busy(historical_text):
    # Sanitized CMM reproduction: completed thought remains within the 32-row
    # footer window above an empty composer. No live queue controls are present.
    screen = (
        f"{historical_text}\n"
        "● Explored 2 files (status.json, completion.json) (ctrl+o to expand)\n"
        "\n▸ Thought for 9s, 267 tokens\n"
        "  Verified that the completed closure receipt is synchronized.\n"
        "────────────────────────────────────────────────────────────────\n"
        ">\n"
        "────────────────────────────────────────────────────────────────\n"
        "? for shortcuts                         Gemini 4 Argon · high\n"
    )
    assert supervisor.terminal_busy_reason(screen) is None


@pytest.mark.parametrize("controls", ["both", "send_immediately", "edit_queued"])
def test_live_queue_controls_still_block_with_an_empty_composer(controls):
    # Sanitized Community reproduction. Each actual queue control must be
    # sufficient even if the other is clipped out of the terminal snapshot.
    queued = (
        "▸ [MECH-WORKFLOW-example] Read current status... "
        "(alt+m to send immediately)\n"
        if controls in {"both", "send_immediately"} else ""
    )
    footer = ("Press up to edit queued messages" if controls in {"both", "edit_queued"}
              else "? for shortcuts")
    screen = (
        "○ Thought for 5m (Analyzing Current State)\n"
        "● Explored 1 file (status.json) (ctrl+o to expand)\n"
        f"{queued}"
        "────────────────────────────────────────────────────────────────\n"
        ">\n"
        "────────────────────────────────────────────────────────────────\n"
        f"  {footer}                         Gemini 4 Argon · high\n"
    )
    assert supervisor.terminal_busy_reason(screen) == "busy, background, or queued terminal state"


@pytest.mark.parametrize("status", ["1 message queued", "2 tasks queued", "Queued messages: 3", "queued task: 1"])
@pytest.mark.parametrize("layout", ["{status}", "Gemini high · {status}", "{status} · Gemini high", "Gemini high · {status} · /tasks"])
def test_positive_queue_count_still_blocks(status, layout):
    screen = "border\n>\nborder\n" + layout.format(status=status) + "\n"
    assert supervisor.terminal_busy_reason(screen) == "busy, background, or queued terminal state"


@pytest.mark.parametrize("reason", ["native execution is busy", "nonempty composer", "approval menu", "queued task"])
def test_unready_sessions_never_receive_transition(setup, reason):
    setup.observation.update(ready=False, readiness_reason=reason)
    assert "action" not in supervisor.decide(setup.ledger, setup.observation)


def test_active_idle_goal_gets_assessment_not_next_goal(setup):
    setup.observation["goal_state"] = "active"
    assert supervisor.decide(setup.ledger, setup.observation)["action"] == "assess_and_finalize"


@pytest.mark.parametrize("state", ["reserved", "sent", "uncertain", "accepted"])
def test_reserved_and_uncertain_actions_never_repeat_on_restart(setup, state):
    decision = supervisor.decide(setup.ledger, setup.observation)
    setup.ledger["actions"][decision["action_id"]] = {"kind": "finalize", "stage": 1, "state": state}
    restored = json.loads(json.dumps(setup.ledger))
    assert "action" not in supervisor.decide(restored, setup.observation)


def test_old_completion_or_user_started_goal_cannot_advance(setup):
    setup.ledger.update(awaiting_goal=True, stage=2)
    setup.observation["goal_identity"]["start_step_index"] += 1
    assert "action" not in supervisor.decide(setup.ledger, setup.observation)


def test_active_native_goal_requires_explicit_audited_override(setup):
    setup.observation["goal_state"] = "active"
    with pytest.raises(supervisor.SupervisorError, match="not completed"):
        supervisor.completion_authority(setup.target, setup.ledger, setup.observation)
    setup.target["allow_receipt_completion_override"] = True
    with pytest.raises(supervisor.SupervisorError, match="not completed"):
        supervisor.completion_authority(setup.target, setup.ledger, setup.observation)
    setup.ledger["actions"]["x"] = {"state": "accepted", "stage": 1, "goal_identity": dict(GOAL)}
    assert supervisor.completion_authority(setup.target, setup.ledger, setup.observation) == "verified_receipt_override"


def test_cancelled_goal_is_not_automatically_resumed(setup):
    setup.observation["goal_state"] = "cancelled"
    assert "action" not in supervisor.decide(setup.ledger, setup.observation)


def test_legacy_four_stage_pipeline_requires_migration_instead_of_completion(setup):
    setup.ledger["stage"] = 5
    assert supervisor.decide(setup.ledger, setup.observation)["phase"] == "requires_migration"


def test_receipt_from_status_template_and_contract_validates(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("no delivery"))
    instance.save(setup.target, setup.ledger)
    instance.sweep(apply=False)
    directory = instance.directory(setup.target)
    status = json.loads((directory / "status.json").read_text())
    contract, receipt = status["receipt_contract"], status["receipt_template"]
    assert not receipt["goal_complete"] and not receipt["issues"]
    assert "repository" in contract["artifact_paths"] and "absolute" in contract["artifact_paths"]
    receipt.update(goal_complete=True, coverage=setup.receipt["coverage"], cleanup=setup.receipt["cleanup"],
                   pr=setup.receipt["pr"], deliverable_commits=[HEAD, FIX])
    receipt["review"].update(receipt["coverage"], status=contract["review.status"], head_sha=HEAD,
                             remaining_findings=contract["review.remaining_findings"])
    receipt["validation"][0].update(receipt["coverage"], command="check", head_sha=HEAD,
                                    status=contract["validation[].status"])
    receipt["issues"] = [dict(contract["issue_example"], number=23, fix_commit_sha=FIX)]
    assert contract["issue_example"]["disposition"] == contract["issues[].disposition"]
    assert not supervisor.validate_receipt(receipt, setup.ledger, setup.target, directory)
    prompt = supervisor.message_for(setup.target, setup.ledger, status["decision"], directory)
    assert "receipt_contract" in prompt and "MECH_SESSION_WORKFLOWS.md#closure-receipts-and-verification" in prompt


def test_receipt_reports_independent_fields_and_values(setup):
    setup.receipt["review"].update(status="approved", remaining_findings=2, head_sha=FIX)
    setup.receipt["validation"][0].update(status="failed", head_sha=FIX, command="")
    setup.receipt["issues"] = ["https://example.invalid/issues/1", {"number": 0, "disposition": "open"}]
    errors = supervisor.validate_receipt(setup.receipt, setup.ledger, setup.target, setup.runtime)
    assert 'review.status must be "complete" (found "approved")' in errors
    assert 'validation[0].status must be "passed" (found "failed")' in errors
    for field in ("review.remaining_findings", "review.head_sha", "validation[0].command",
                  "validation[0].head_sha", "issues[1].number", "issues[1].disposition", "issues[1].fix_commit_sha"):
        assert any(error.startswith(field) and "found" in error for error in errors), (field, errors)
    assert any(error.startswith("issues[0]") and "object" in error and "string" in error for error in errors)


def test_receipt_artifact_suggests_absolute_runtime_path_without_accepting_it(setup):
    runtime_file = setup.runtime / "only-here.txt"
    runtime_file.write_text("fixture")
    setup.receipt["review"].update(artifact=runtime_file.name, sha256=hashlib.sha256(runtime_file.read_bytes()).hexdigest())
    errors = supervisor.validate_receipt(setup.receipt, setup.ledger, setup.target, setup.runtime)
    assert len(errors) == 1
    assert all(word in errors[0] for word in ("review.artifact", "repository", "runtime", "absolute"))
    setup.receipt["review"]["artifact"] = str(runtime_file)
    assert not supervisor.validate_receipt(setup.receipt, setup.ledger, setup.target, setup.runtime)


def test_matching_receipt_and_independent_remote_proof_pass(setup):
    assert not supervisor.validate_receipt(setup.receipt, setup.ledger, setup.target, setup.runtime)
    proof = supervisor.verify_remote_receipt(setup.receipt, setup.ledger, setup.target, GitHubFixture())
    assert proof["head_sha"] == HEAD and proof["merge_commit_sha"] == MERGE


@pytest.mark.parametrize("mutation", [
    lambda r: r.update(run_id="other"),
    lambda r: r.update(stage=2),
    lambda r: r["goal_identity"].update(start_step_index=13),
    lambda r: r["review"].update(head_sha="d" * 40),
    lambda r: r["review"].update(remaining_findings=1),
    lambda r: r["validation"][0].update(status="failed"),
    lambda r: r["issues"][0].update(disposition="deferred"),
    lambda r: r["coverage"].update(sha256="0" * 64),
    lambda r: r["coverage"].update(artifact="/outside/secret"),
    lambda r: r["cleanup"].update(local_branch_deleted=False),
])
def test_receipt_scope_review_validation_and_artifacts_are_required(setup, mutation):
    mutation(setup.receipt)
    assert supervisor.validate_receipt(setup.receipt, setup.ledger, setup.target, setup.runtime)


@pytest.mark.parametrize("attribute,value,error", [
    ("dirty", " M data/record.yaml\n", "not clean"),
    ("branch", "unrelated-work", "default branch"),
    ("remote_code", 0, "remote branch"),
    ("remote_code", 128, "remote branch"),
    ("local_code", 0, "local branch"),
    ("local_code", 128, "local branch"),
    ("ancestor_code", 1, "does not contain"),
    ("ancestor_code", 128, "does not contain"),
    ("checks", [], "CI"),
    ("checks", [{"bucket": "pending"}], "CI"),
    ("issue", {"state": "open"}, "not closed"),
    ("commits", [[{"sha": HEAD}]], "not closed"),
])
def test_remote_proof_fails_closed(setup, attribute, value, error):
    remote = GitHubFixture()
    setattr(remote, attribute, value)
    with pytest.raises(supervisor.SupervisorError, match=error):
        supervisor.verify_remote_receipt(setup.receipt, setup.ledger, setup.target, remote)


@pytest.mark.parametrize("mutation", [
    lambda pr: pr.update(merged=False),
    lambda pr: pr["head"].update(sha="d" * 40),
    lambda pr: pr["base"].update(ref="other"),
    lambda pr: pr["head"]["repo"].update(full_name="Other/TraitMech"),
])
def test_open_queued_or_wrong_identity_pr_cannot_advance(setup, mutation):
    remote = GitHubFixture()
    mutation(remote.pr)
    with pytest.raises(supervisor.SupervisorError, match="not actually merged"):
        supervisor.verify_remote_receipt(setup.receipt, setup.ledger, setup.target, remote)


def no_change_receipt(setup):
    receipt = copy.deepcopy(setup.receipt)
    receipt.update(status="no_changes", pr=None, issues=[],
                   no_changes={"head_sha": HEAD, "explanation": "Audited scope already satisfied",
                               "no_goal_owned_changes": True, "no_open_goal_pr": True})
    return receipt


def test_no_change_requires_clean_unchanged_baseline_and_repo_wide_pr_inventory(setup):
    receipt = no_change_receipt(setup)
    assert not supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime)
    remote = GitHubFixture()
    assert supervisor.verify_remote_receipt(receipt, setup.ledger, setup.target, remote)["status"] == "no_changes"
    remote.open_prs = [{"number": 81}]
    with pytest.raises(supervisor.SupervisorError, match="open PR"):
        supervisor.verify_remote_receipt(receipt, setup.ledger, setup.target, remote)
    remote.open_prs = []
    setup.ledger["baseline_status"] = "?? data/new-goal-record.yaml\n"
    with pytest.raises(supervisor.SupervisorError, match="initially uncommitted"):
        supervisor.verify_remote_receipt(receipt, setup.ledger, setup.target, remote)


def make_instance(setup, monkeypatch, send):
    notifier = SimpleNamespace(jxa=send)
    instance = supervisor.Supervisor(setup.config, native=SimpleNamespace(), notifier=notifier, runner=GitHubFixture())
    monkeypatch.setattr(instance, "observe", lambda target, **kwargs: copy.deepcopy(setup.observation))
    return instance



def record_native_input(setup, action, *, index=None, declaration=None):
    """Fixture actual native text proof, deliberately distinct from history."""
    action.setdefault("message", "/goal next objective [" + action["marker"] + "]")
    action.setdefault("native_step_index", 12)
    action.setdefault("goal_identity", copy.deepcopy(setup.observation["goal_identity"]))
    declaration = action["kind"] == "start_goal" if declaration is None else declaration
    index = index if index is not None else action["native_step_index"] + 1
    created = datetime.fromtimestamp((action["reserved_epoch_ms"] + 1) / 1000, timezone.utc).isoformat()
    native = setup.observation["native"]
    native.update(root=setup.target["root"], workspace_identity={"verified": True},
                  user_input_evidence={"schema_version": 1, "truncated": False, "inputs": [{
                      "step_index": index, "status_number": 3, "created_at": created, "supported_input_shape": True,
                      "text_sha256": hashlib.sha256(action["message"].encode()).hexdigest(),
                      "text_length": len(action["message"]), "native_goal_declaration": declaration}]})
    if action["kind"] == "start_goal":
        setup.observation["goal_identity"].update(start_step_index=index, started_at=created)
        native["current_goal"].update(start_step_index=index, started_at=created)
    return native["user_input_evidence"]["inputs"][0]


def test_dispatch_reserves_durable_intent_before_input_and_timeout_is_not_retried(setup, monkeypatch):
    def timeout(*args):
        saved = json.loads((setup.runtime / "traitmech/ledger.json").read_text())
        assert next(iter(saved["actions"].values()))["state"] == "reserved"
        raise TimeoutError("delivery acknowledgement lost")

    instance = make_instance(setup, monkeypatch, timeout)
    decision = supervisor.decide(setup.ledger, setup.observation)
    result = instance.dispatch(setup.target, setup.ledger, decision)
    assert result["state"] == "uncertain"
    restored = json.loads((setup.runtime / "traitmech/ledger.json").read_text())
    assert "action" not in supervisor.decide(restored, setup.observation)


def test_dispatch_rechecks_changed_goal_and_does_not_type(setup, monkeypatch):
    decision = supervisor.decide(setup.ledger, setup.observation)
    setup.observation["goal_identity"]["start_step_index"] += 1
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    assert instance.dispatch(setup.target, setup.ledger, decision)["state"] == "not-sent"
    assert not setup.ledger["actions"]


def test_shared_input_lock_prevents_concurrent_terminal_writer(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    decision = supervisor.decide(setup.ledger, setup.observation)
    lock = Path(setup.config["input_lock_dir"]) / "ttys030.lock"
    with supervisor.file_lock(lock):
        with pytest.raises(BlockingIOError):
            instance.dispatch(setup.target, setup.ledger, decision)


def test_native_history_marker_alone_does_not_accept_or_retry(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    action = {"state": "uncertain", "stage": 1, "kind": "finalize", "marker": "MECH-WORKFLOW-test",
              "reserved_epoch_ms": 100, "native_session_id": setup.target["native_session_id"]}
    setup.ledger["actions"]["test"] = action
    Path(setup.config["history_path"]).write_text(json.dumps({"workspace": setup.target["root"],
        "conversationId": setup.target["native_session_id"],
        "timestamp": 101, "display": "[MECH-WORKFLOW-test] instruction"}) + "\n")
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    assert action["state"] == "uncertain"
    assert "action" not in supervisor.decide(setup.ledger, setup.observation)


@pytest.mark.parametrize("busy", ["native execution is busy", "busy, background, or queued terminal state"])
def test_waiting_blocker_guide_matches_busy_sweep_with_invalid_review(setup, monkeypatch, busy):
    from kg_microbe_fleet import load_fleet_manifest
    from kg_microbe_progress.cycle_status import build_export

    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    instance.save(setup.target, setup.ledger)
    supervisor.atomic_json(setup.runtime / "config.json", setup.config)
    directory = instance.directory(setup.target)
    setup.observation.update(ready=False, readiness_reason=busy)

    def waiting_code(reason):
        instance.sweep(apply=False)
        ledger = json.loads((directory / "ledger.json").read_text())
        assert (ledger["phase"], ledger["blocked_reason"]) == ("waiting", reason)
        document, _ = build_export([setup.runtime], manifest=load_fleet_manifest(),
                                   now=datetime.now(timezone.utc))
        return document["repositories"][0]["status"]["blocker_code"]

    ordinary = waiting_code(busy)
    setup.receipt["review"]["remaining_findings"] = 1
    supervisor.atomic_json(directory / "completion.json", setup.receipt)
    review_error = "review.remaining_findings must be 0 (found 1)"
    repaired = waiting_code(review_error)
    assert (ordinary, repaired) == ("agent_busy", "none")

    # The guide's waiting examples must agree with the two observed exports.
    guide = (Path(__file__).parents[1] / "docs/guides/MECH_SESSION_WORKFLOWS.md").read_text()
    section = guide.split("## Exporting cycle status", 1)[1].split("\n## ", 1)[0]
    assert f"| `decide()` | `{busy}` | `{ordinary}` |" in section
    assert f"| `repair_decision()` | `{review_error}` | `{repaired}` |" in section


def test_observe_mode_never_sends_and_archived_receipt_does_not_block_new_stage(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("observe must not type"))
    instance.save(setup.target, setup.ledger)
    directory = instance.directory(setup.target)
    supervisor.atomic_json(directory / "completion.json", setup.receipt)
    dashboard = instance.sweep(apply=False)
    assert dashboard["sessions"][0]["stage"] == 2
    saved = json.loads((directory / "ledger.json").read_text())
    assert saved["awaiting_goal"] and not saved["actions"]
    # Adopted stage 2 will overwrite completion.json eventually. Until then the
    # exact previously verified receipt is harmless, not a stale-proof blocker.
    saved.update(awaiting_goal=False)
    saved["adopted_goal"]["start_step_index"] = 20
    instance.save(setup.target, saved)
    setup.observation["goal_identity"]["start_step_index"] = 20
    setup.observation["native"]["current_goal"]["start_step_index"] = 20
    assert instance.sweep(apply=False)["sessions"][0]["phase"] == "ready_to_dispatch"


def test_new_goal_marker_adoption_preserves_pre_goal_clean_baseline(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    setup.ledger.update(stage=2, awaiting_goal=True)
    setup.ledger["actions"]["next"] = {"kind": "start_goal", "stage": 2, "state": "sent",
        "marker": "MECH-WORKFLOW-next", "reserved_epoch_ms": 1,
        "native_session_id": setup.target["native_session_id"]}
    setup.observation["goal_identity"]["start_step_index"] = 40
    setup.observation["native"]["current_goal"].update(start_step_index=40, goal_text="next MECH-WORKFLOW-next")
    record_native_input(setup, setup.ledger["actions"]["next"], index=40)
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    assert not setup.ledger["awaiting_goal"]
    assert setup.ledger["adopted_goal"]["start_step_index"] == 40
    assert setup.ledger["baseline_head"] == HEAD and setup.ledger["baseline_status"] == ""


def test_claw_session_status_distinguishes_local_supervisors(setup, monkeypatch):
    at = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(supervisor, "now", lambda: at.isoformat())
    paths = []
    for role, keys in [("review", ["amber", "violet"]), ("queue", ["green"])]:
        state = copy.deepcopy(setup)
        runtime = setup.runtime.parent / role
        runtime.mkdir()
        state.config.update(runtime_dir=str(runtime), run_id=f"run-{role}",
                            claw_session={"role": role, "host_label": "example-host", "task": f"Check {role}"},
                            targets=[dict(setup.target, repository_key=key) for key in keys])
        instance = make_instance(state, monkeypatch, lambda *_: pytest.fail("no delivery"))
        monkeypatch.setattr(instance, "durability", lambda *_: {
            "schema_version": "1.0.0", "observed_at": at.isoformat(), "status": "healthy",
            "alert": False, "complete": True, "repository_count": 1, "unpushed_commits": 0,
            "at_risk_files": 0, "overdue_files": 0,
        })
        monkeypatch.setattr(instance, "baseline", lambda *_: None)
        state.observation["ready"] = False
        instance.sweep(apply=False)
        paths.append(runtime / "claw-session.json")
        assert paths[-1].is_file()

    for path, role, keys in zip(paths, ["review", "queue"], [["amber", "violet"], ["green"]]):
        status = supervisor.read_claw_session(path.parent, at=at)
        assert status == json.loads(path.read_text()) == {
            "run_id": f"run-{role}", "role": role, "host_label": "example-host",
            "task": f"Check {role}", "supervised_mechs": keys, "mode": "observe",
            "last_report_path": "dashboard.json", "updated_at": at.isoformat(),
        }
        assert (path.parent / status["last_report_path"]).is_file()
        assert supervisor.read_claw_session(path.parent, at=at.replace(minute=6)) is None
        assert supervisor.read_claw_session(path.parent, at=at.replace(hour=11)) is None
        supervisor.atomic_json(path.parent / "heartbeat.json", {"running": False, "updated_at": at.isoformat()})
        assert supervisor.read_claw_session(path.parent, at=at) is None
    assert supervisor.read_claw_session(setup.runtime, at=at) is None


def test_claw_session_reader_refuses_missing_or_malformed_status(setup):
    at = datetime.now(timezone.utc)
    supervisor.atomic_json(setup.runtime / "heartbeat.json", {"running": True, "updated_at": at.isoformat()})
    path = setup.runtime / "claw-session.json"
    assert supervisor.read_claw_session(setup.runtime, at=at) is None
    path.write_text("bad json")
    assert supervisor.read_claw_session(setup.runtime, at=at) is None


def test_claw_session_defaults_are_local_and_never_infer_a_host(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("no delivery"))
    instance.save(setup.target, setup.ledger)
    instance.sweep(apply=False)
    status = supervisor.read_claw_session(setup.runtime)
    assert status["host_label"] == "unknown" and status["role"] == "supervisor"
    assert status["supervised_mechs"] == [setup.target["repository_key"]]
    assert setup.target["native_session_id"] not in json.dumps(status)
    path = setup.runtime / "claw-session.json"
    original = path.rename(setup.runtime / "original.json")
    path.symlink_to(original)
    assert supervisor.read_claw_session(setup.runtime) is None


def test_config_refuses_duplicate_targets_and_unverified_skill_locations(setup, monkeypatch):
    monkeypatch.setattr(supervisor, "ROOT", setup.runtime.parents[1])
    assert supervisor.validate_config(setup.config, resolve_repositories=False)
    invalid = copy.deepcopy(setup.config)
    invalid["targets"].append(copy.deepcopy(invalid["targets"][0]))
    with pytest.raises(supervisor.SupervisorError, match="duplicate"):
        supervisor.validate_config(invalid, resolve_repositories=False)
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    setup.target["stages"][0]["skill_paths"] = ["/global/SKILL.md"]
    assert instance.skill_errors(setup.target, 1)


@pytest.mark.parametrize("conversation", [None, "different-conversation"])
def test_other_conversation_history_cannot_accept_a_delivery(setup, monkeypatch, conversation):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    action = {"state": "uncertain", "stage": 1, "kind": "finalize", "marker": "MECH-WORKFLOW-test",
              "reserved_epoch_ms": 100, "native_session_id": setup.target["native_session_id"]}
    setup.ledger["actions"]["test"] = action
    Path(setup.config["history_path"]).write_text(json.dumps({"workspace": setup.target["root"],
        "conversationId": conversation, "timestamp": 101, "display": "[MECH-WORKFLOW-test] instruction"}) + "\n")
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    assert action["state"] == "uncertain"


def test_no_required_ci_must_be_proved_by_live_branch_and_rules(setup):
    remote = GitHubFixture()
    remote.checks = []
    remote.branch_state = {"protected": False}
    assert supervisor.verify_remote_receipt(setup.receipt, setup.ledger, setup.target, remote)["checks"] == []
    remote.rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "test"}]}}]
    with pytest.raises(supervisor.SupervisorError, match="absence of requirements"):
        supervisor.verify_remote_receipt(setup.receipt, setup.ledger, setup.target, remote)


def test_declared_ci_policy_still_applies_without_branch_protection(setup):
    remote = GitHubFixture()
    remote.checks = []
    remote.branch_state = {"protected": False}
    setup.target["required_checks"] = ["tests"]
    with pytest.raises(supervisor.SupervisorError, match="declared CI"):
        supervisor.verify_remote_receipt(setup.receipt, setup.ledger, setup.target, remote)


def test_stalled_instruction_repairs_are_progress_bound_deduplicated_and_capped(setup, monkeypatch):
    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    setup.observation["native"]["last_step"] = {"index": 99}
    setup.ledger["actions"]["initial"] = {"kind": "finalize", "stage": 1, "state": "accepted",
                                         "reserved_epoch_ms": 1, "native_step_index": 80}
    repair = supervisor.decide(setup.ledger, setup.observation)
    assert repair["action"] == "repair_closure"
    setup.ledger["actions"][repair["action_id"]] = {"kind": "repair_closure", "stage": 1,
        "state": "accepted", "reserved_epoch_ms": 2, "native_step_index": 99}
    assert "action" not in supervisor.decide(setup.ledger, setup.observation)
    # New executed work permits a bounded follow-up; the same state does not.
    setup.observation["native"]["last_step"]["index"] = 101
    assert supervisor.decide(setup.ledger, setup.observation)["action"] == "repair_closure"
    for number in (1, 2):
        setup.ledger["actions"][f"repair-{number}"] = {"kind": "repair_closure", "stage": 1,
            "state": "accepted", "reserved_epoch_ms": number + 2, "native_step_index": 99}
    decision = supervisor.decide(setup.ledger, setup.observation)
    assert decision["phase"] == "requires_intervention" and "action" not in decision


def test_three_reminders_leave_room_for_a_specific_receipt_repair(setup, monkeypatch):
    clock = [1000]
    monkeypatch.setattr(supervisor.time, "time", lambda: clock[0])
    instance = make_instance(setup, monkeypatch, lambda *_: "sent")
    ledger = setup.ledger
    ledger["actions"]["initial"] = {"kind": "finalize", "stage": 1, "state": "accepted",
                                    "reserved_epoch_ms": 1, "native_step_index": 1}
    instance.save(setup.target, ledger)
    directory = instance.directory(setup.target)

    def deliver(decision):
        assert decision["action"] == "repair_closure"
        action = instance.dispatch(setup.target, ledger, decision)
        assert action["state"] == "uncertain"
        ledger["actions"][decision["action_id"]]["state"] = "accepted"  # Simulated acceptance.
        instance.save(setup.target, ledger)
        clock[0] += 61
        setup.observation["native"]["last_step"]["index"] += 1

    for _ in range(3):
        deliver(supervisor.decide(ledger, setup.observation))
    assert "action" not in supervisor.decide(ledger, setup.observation)
    path = directory / "completion.json"
    path.write_text('{"status":"incomplete"}')
    receipt_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    reason = "test verifier found missing validation"
    decision = supervisor.repair_decision(ledger, setup.observation, reason, receipt_hash)
    deliver(decision)
    saved = json.loads((directory / "ledger.json").read_text())
    action = saved["actions"][decision["action_id"]]
    assert reason in json.loads(Path(action["instruction_artifact"]["path"]).read_text())["instruction"]
    assert "action" not in supervisor.repair_decision(saved, setup.observation, reason, receipt_hash)
    assert supervisor.repair_decision(saved, setup.observation, "changed reason", receipt_hash)["action"]
    assert supervisor.repair_decision(saved, setup.observation, reason, "b" * 64)["action"]


def test_identical_receipt_error_does_not_spend_a_slot_after_new_work(setup, monkeypatch):
    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    setup.ledger["actions"]["earlier"] = {
        "kind": "repair_closure", "stage": 1, "state": "accepted", "reserved_epoch_ms": 1,
        "native_step_index": 1, "receipt_hash": "a" * 64, "repair_reason": "invalid evidence",
    }
    decision = supervisor.repair_decision(setup.ledger, setup.observation, "invalid evidence", "a" * 64)
    assert "action" not in decision


@pytest.mark.parametrize("delivery", ["artifact", "inline", "changed"])
def test_upgrade_keeps_old_reminders_out_of_correction_budget(setup, monkeypatch, delivery):
    from kg_microbe_workflows.instructions import prepare_instruction

    clock = [1000]
    monkeypatch.setattr(supervisor.time, "time", lambda: clock[0])
    instance = make_instance(setup, monkeypatch, lambda *_: "sent")
    directory = instance.directory(setup.target)
    path = directory / "completion.json"
    supervisor.atomic_json(path, setup.receipt)
    ledger = setup.ledger
    ledger.update(stage=2, completed_stages=[{"stage": 1, "receipt_sha256": supervisor.digest(setup.receipt)}])
    # The old supervisor hashed the previous stage's file even for reminders.
    archived_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    for step in range(1, 4):
        context = supervisor.digest([supervisor.MISSING_RECEIPT, step, archived_hash])
        key = supervisor.action_id(ledger, "repair_closure:" + context)
        message = (f"[MECH-WORKFLOW-{key}] The independent verifier reports: "
                   "accepted instruction finished or stalled without a valid closure receipt. "
                   "Re-read current status and existing PR/review/issues before acting; reuse proven completed steps.")
        if delivery == "inline":
            recorded = {"message": message, "message_sha256": hashlib.sha256(message.encode()).hexdigest()}
        else:
            recorded = prepare_instruction(directory, {"action_id": key, "kind": "repair_closure"}, message)
            if delivery == "changed":
                with Path(recorded["instruction_artifact"]["path"]).open("ab") as stream:
                    stream.write(b" ")  # Still valid JSON, but no longer verified.
        ledger["actions"][key] = {
            "id": key, "kind": "repair_closure", "stage": 2, "state": "accepted",
            "reserved_epoch_ms": step, "native_step_index": step, **recorded,
        }
    instance.save(setup.target, ledger)

    def next_decision():
        instance.sweep(apply=False)
        return supervisor.read_json(directory / "status.json")["decision"]

    exhausted = next_decision()
    assert exhausted["phase"] == "requires_intervention"
    for field, value in [("status", "pending"), ("remaining_findings", 1), ("head_sha", FIX)]:
        receipt = copy.deepcopy(setup.receipt)
        receipt["stage"] = 2
        receipt["review"][field] = value
        supervisor.atomic_json(path, receipt)
        decision = next_decision()
        if delivery == "changed" and field == "remaining_findings":
            assert decision["phase"] == "requires_intervention"
            assert [row["classification"] for row in decision["repair_history"][:3]] == ["unknown_legacy_counted"] * 3
            return
        assert decision.get("action") == "repair_closure", (field, decision)
        assert f"review.{field}" in decision["repair_reason"]
        assert instance.dispatch(setup.target, ledger, decision)["state"] == "uncertain"
        ledger["actions"][decision["action_id"]]["state"] = "accepted"
        instance.save(setup.target, ledger)
        clock[0] += 61
        setup.observation["native"]["last_step"]["index"] += 1
    assert [row["repair_reason"] for row in exhausted["repair_history"]] == [supervisor.MISSING_RECEIPT] * 3
    # The extra slot for a previously unseen error is still available.
    receipt["review"]["head_sha"] = MERGE
    supervisor.atomic_json(path, receipt)
    assert next_decision()["action"] == "repair_closure"


def test_old_repair_id_still_suppresses_identical_error(setup, monkeypatch):
    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    # Pre-upgrade ledgers recorded the reason and receipt only in the action ID.
    context = supervisor.digest(["same error", 1, "a" * 64])
    key = supervisor.action_id(setup.ledger, "repair_closure:" + context)
    setup.ledger["actions"][key] = {
        "id": key, "kind": "repair_closure", "stage": 1, "state": "accepted",
        "reserved_epoch_ms": 1, "native_step_index": 1,
    }
    assert "action" not in supervisor.repair_decision(setup.ledger, setup.observation, "same error", "a" * 64)


def test_receipt_budget_records_history_and_allows_only_one_unseen_error(setup, monkeypatch):
    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    for n in range(4):
        if n == 3:
            retry = supervisor.repair_decision(setup.ledger, setup.observation, "reason 3", "f" * 64)
            assert retry["action"] == "repair_closure"
        setup.ledger["actions"][str(n)] = {
            "kind": "repair_closure", "stage": 1, "state": "accepted", "reserved_epoch_ms": n,
            "native_step_index": n, "receipt_hash": str(n) * 64, "repair_reason": f"reason {n}",
        }
    for reason, known in [("reason 2", True), ("another error", False)]:
        result = supervisor.repair_decision(setup.ledger, setup.observation, reason, "e" * 64)
        assert result["phase"] == "requires_intervention" and "action" not in result
        assert result["current_reason_dispatched"] is known
        assert [(a["repair_reason"], a["reserved_epoch_ms"]) for a in result["repair_history"]] == [
            (f"reason {n}", n) for n in range(4)
        ]


def test_busy_or_uncertain_stall_never_triggers_repair(setup):
    setup.ledger["actions"]["initial"] = {"kind": "finalize", "stage": 1, "state": "uncertain",
        "reserved_epoch_ms": 1, "native_step_index": 80}
    setup.observation["native"]["last_step"] = {"index": 99}
    assert "action" not in supervisor.repair_decision(setup.ledger, setup.observation, "invalid receipt")
    setup.ledger["actions"]["initial"]["state"] = "accepted"
    setup.observation["ready"] = False
    assert "action" not in supervisor.repair_decision(setup.ledger, setup.observation, "invalid receipt")


def test_runtime_symlinks_cannot_redirect_receipts_or_output(setup, monkeypatch, tmp_path):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    instance.save(setup.target, setup.ledger)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(setup.receipt))
    (instance.directory(setup.target) / "completion.json").symlink_to(outside)
    dashboard = instance.sweep(apply=False)
    assert dashboard["sessions"][0]["phase"] == "closure_blocked"
    assert "regular file" in dashboard["sessions"][0]["reason"]
    outside_dir = tmp_path / "outside-directory"
    outside_dir.mkdir()
    (instance.directory(setup.target) / "receipts").symlink_to(outside_dir, target_is_directory=True)
    with pytest.raises(supervisor.SupervisorError, match="escapes"):
        instance.write(instance.directory(setup.target) / "receipts/unsafe.json", {})
    assert not (outside_dir / "unsafe.json").exists()


def test_repair_dispatch_uses_same_reason_and_receipt_hash_then_refuses_changed_receipt(setup, monkeypatch):
    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    setup.observation["native"]["last_step"] = {"index": 99}
    setup.ledger["actions"]["initial"] = {"kind": "finalize", "stage": 1, "state": "accepted",
                                         "reserved_epoch_ms": 1, "native_step_index": 80}
    sent = []
    instance = make_instance(setup, monkeypatch, lambda source, value: sent.append(value["message"]) or "sent")
    instance.save(setup.target, setup.ledger)
    path = instance.directory(setup.target) / "completion.json"
    path.write_text('{"incomplete": true}')
    receipt_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    decision = supervisor.repair_decision(setup.ledger, setup.observation, "missing validation", receipt_hash)
    assert instance.dispatch(setup.target, setup.ledger, decision)["state"] == "uncertain"
    action = setup.ledger["actions"][decision["action_id"]]
    assert sent[0] == action["message"]
    instruction = json.loads(Path(action["instruction_artifact"]["path"]).read_text())
    assert "missing validation" in instruction["instruction"]
    path.write_text('{"corrected": true}')
    assert instance.dispatch(setup.target, setup.ledger, decision)["state"] == "not-sent"
    assert len(sent) == 1


def test_first_adoption_refuses_goal_that_changed_since_assessment(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    setup.ledger["adopted_goal"] = None
    setup.observation["goal_identity"]["start_step_index"] += 1
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    assert setup.ledger["adopted_goal"] is None
    assert "reassessment" in setup.observation["error"]


@pytest.mark.parametrize("applicability", ["blocked", "prerequisite_blocked", "representation_gap", "adapter_needed", "unknown"])
def test_file_presence_does_not_waive_skill_prerequisites(setup, monkeypatch, applicability):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    setup.target["stages"][0]["applicability"] = applicability
    assert instance.skill_errors(setup.target, 1)


def test_progress_is_identity_bound_and_never_completion_authority(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    instance.save(setup.target, setup.ledger)
    progress = {"run_id": setup.ledger["run_id"], "repository_key": "traitmech", "stage": 1,
                "goal_identity": dict(GOAL), "phase": "PR merged"}
    supervisor.atomic_json(instance.directory(setup.target) / "progress.json", progress)
    assert instance.progress(setup.target, setup.ledger)["authority"] == "informational_only"
    assert supervisor.decide(setup.ledger, setup.observation)["action"] == "finalize"
    progress["goal_identity"]["start_step_index"] += 1
    supervisor.atomic_json(instance.directory(setup.target) / "progress.json", progress)
    assert instance.progress(setup.target, setup.ledger)["authority"] == "ignored"


def test_fresh_matching_blocked_progress_suppresses_automatic_repairs(setup):
    setup.observation["agent_progress"] = {"authority": "informational_only", "stage": 1,
        "current": True, "phase": "blocked", "summary": "native writer prerequisite unavailable"}
    decision = supervisor.repair_decision(setup.ledger, setup.observation, "receipt missing")
    assert decision["phase"] == "requires_intervention"
    assert "writer prerequisite" in decision["reason"] and "action" not in decision


@pytest.mark.parametrize("separator", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize("matching_cwd", [True, False])
def test_actual_delivery_javascript_handles_macos_line_endings_and_stale_windows(setup, separator, matching_cwd):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is needed to execute the actual JXA-compatible delivery code offline")
    expected = {"pid": setup.target["pid"], "window": 1, "tab": 1, "tty": setup.target["tty"],
                "identity": setup.target["process_identity"], "cwd": setup.target["root"],
                "screen": "verified idle screen", "message": "one authorized workflow instruction"}
    cwd = expected["cwd"] if matching_cwd else "/different/repository"
    fixture = {"expected": expected, "cwd_output": separator.join(["p1234", "fcwd", "n" + cwd])}
    harness = r'''
const fixture = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const sent = [];
const tab = {tty: () => fixture.expected.tty, contents: () => fixture.expected.screen};
const terminal = {
    windows: () => [{id: () => {throw new Error("Can't get object.");}},
                   {id: () => 1, tabs: () => [tab]}],
    doScript: (message, options) => {if (options.in !== tab) throw new Error('wrong tab'); sent.push(message);}
};
const system = {doShellScript: command => {
    if (command.includes('/usr/sbin/lsof')) return fixture.cwd_output;
    if (command.includes('pgid=,tpgid=')) return '1234 1234';
    if (command.includes('/bin/ps -p')) return fixture.expected.identity;
    throw new Error('unexpected shell command');
}};
function Application(name) {if (name !== 'Terminal') throw new Error('unexpected application'); return terminal;}
Application.currentApplication = () => system;
'''
    harness += supervisor.SEND_JS
    harness += "\nconst outcome = run([JSON.stringify(fixture.expected)]); process.stdout.write(JSON.stringify({outcome,sent}));\n"
    result = subprocess.run([node, "-e", harness], input=json.dumps(fixture), text=True,
                            capture_output=True, check=True, timeout=10)
    actual = json.loads(result.stdout)
    assert actual == ({"outcome": "sent", "sent": [expected["message"]]} if matching_cwd
                      else {"outcome": "identity-changed", "sent": []})


@pytest.mark.parametrize("receipt_error", [False, True])
def test_cancelled_goal_blocks_repairs_after_accepted_instruction(setup, receipt_error):
    setup.observation.update(goal_state="cancelled")
    setup.observation["native"]["last_step"] = {"index": 99}
    setup.ledger["actions"]["initial"] = {"kind": "assess_and_finalize", "stage": 1, "state": "accepted",
        "reserved_epoch_ms": 1, "native_step_index": 80}
    decision = (supervisor.repair_decision(setup.ledger, setup.observation, "invalid receipt")
                if receipt_error else supervisor.decide(setup.ledger, setup.observation))
    assert decision["phase"] == "blocked" and "action" not in decision
    assert "cancelled" in decision["reason"]


def test_definitively_unsent_repair_retries_without_waiting_for_acceptance(setup, monkeypatch):
    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    setup.observation["native"]["last_step"] = {"index": 99}
    setup.ledger["actions"]["initial"] = {"kind": "finalize", "stage": 1, "state": "accepted",
        "reserved_epoch_ms": 1, "native_step_index": 80}
    outcomes = iter(["screen-changed", "sent"])
    instance = make_instance(setup, monkeypatch, lambda *_: next(outcomes))
    first = supervisor.decide(setup.ledger, setup.observation)
    assert instance.dispatch(setup.target, setup.ledger, first)["state"] == "not-sent"
    # The UI rejected input definitively. No new native work or acceptance can
    # occur because of this attempt, so the same repair must remain retryable.
    retry = supervisor.decide(setup.ledger, setup.observation)
    assert retry["action"] == "repair_closure" and retry["action_id"] == first["action_id"]
    assert instance.dispatch(setup.target, setup.ledger, retry)["state"] == "uncertain"


def test_definitively_unsent_repairs_do_not_exhaust_delivery_allowance(setup, monkeypatch):
    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    setup.observation["native"]["last_step"] = {"index": 99}
    setup.ledger["actions"]["initial"] = {"kind": "finalize", "stage": 1, "state": "accepted",
        "reserved_epoch_ms": 1, "native_step_index": 80}
    for index in range(3):
        setup.ledger["actions"][f"unsent-{index}"] = {"kind": "repair_closure", "stage": 1, "state": "not-sent",
            "reserved_epoch_ms": index + 2, "native_step_index": 99}
    assert supervisor.decide(setup.ledger, setup.observation)["action"] == "repair_closure"


@pytest.mark.parametrize("failure_point", ["archive", "baseline"])
def test_closure_preparation_failure_does_not_persist_partial_transition(setup, monkeypatch, failure_point):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("observe must not type"))
    instance.save(setup.target, setup.ledger)
    directory = instance.directory(setup.target)
    supervisor.atomic_json(directory / "completion.json", setup.receipt)
    if failure_point == "archive":
        original = instance.write

        def fail_archive(path, value):
            if "receipts" in path.parts:
                raise OSError("archive temporarily unavailable")
            return original(path, value)

        monkeypatch.setattr(instance, "write", fail_archive)
    else:
        original = instance.baseline

        def fail_baseline(target, ledger):
            if "baseline_head" not in ledger:
                raise OSError("baseline temporarily unavailable")
            return original(target, ledger)

        monkeypatch.setattr(instance, "baseline", fail_baseline)
    instance.sweep(apply=False)
    saved = supervisor.read_json(directory / "ledger.json")
    assert saved["stage"] == 1 and saved["completed_stages"] == []
    assert saved["baseline_head"] == HEAD and saved["baseline_status"] == ""
    monkeypatch.setattr(instance, "write" if failure_point == "archive" else "baseline", original)
    assert instance.sweep(apply=False)["sessions"][0]["stage"] == 2
    saved = supervisor.read_json(directory / "ledger.json")
    assert len(saved["completed_stages"]) == 1 and saved["awaiting_goal"]


def test_stop_file_blocks_direct_dispatch(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("STOP must prevent transport"))
    (setup.runtime / "STOP").touch()
    decision = supervisor.decide(setup.ledger, setup.observation)
    assert instance.dispatch(setup.target, setup.ledger, decision)["state"] == "not-sent"
    assert not setup.ledger["actions"]


@pytest.mark.parametrize("stop_point", ["observation", "reservation"])
def test_signal_stop_during_dispatch_prevents_transport(setup, monkeypatch, stop_point):
    stopped = False
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("signal must prevent transport"))
    instance.stop_requested = lambda: stopped
    if stop_point == "observation":
        def observe(*args, **kwargs):
            nonlocal stopped
            stopped = True
            return copy.deepcopy(setup.observation)
        monkeypatch.setattr(instance, "observe", observe)
    else:
        original = instance.save

        def save(target, ledger):
            nonlocal stopped
            original(target, ledger)
            stopped = True

        monkeypatch.setattr(instance, "save", save)
    decision = supervisor.decide(setup.ledger, setup.observation)
    result = instance.dispatch(setup.target, setup.ledger, decision)
    assert result["state"] == "not-sent"
    assert all(action["state"] == "not-sent" for action in setup.ledger["actions"].values())


def test_stop_requested_mid_sweep_prevents_visiting_later_targets(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("no real transport"))
    other = {**setup.target, "repository_key": "othermech"}
    setup.config["targets"].append(other)
    observed = []

    def observe(target, **kwargs):
        observed.append(target["repository_key"])
        return copy.deepcopy(setup.observation)

    def dispatch(*args):
        (setup.runtime / "STOP").touch()
        return {"state": "not-sent"}

    monkeypatch.setattr(instance, "observe", observe)
    monkeypatch.setattr(instance, "dispatch", dispatch)
    dashboard = instance.sweep(apply=True)
    assert observed == ["traitmech"]
    assert [row["repository"] for row in dashboard["sessions"]] == ["traitmech"]


def test_heartbeat_records_the_manifest_loaded_by_this_supervisor(setup, tmp_path, monkeypatch):
    from kg_microbe_fleet import default_manifest_path
    from plugins.repository_settings import RepositorySettings

    source = tmp_path / "fleet.yaml"
    (tmp_path / ".env").touch()
    original = default_manifest_path().read_bytes() + b"# supervisor selection\n"
    source.write_bytes(original)
    expected = hashlib.sha256(original).hexdigest()
    monkeypatch.setenv("KG_MICROBE_FLEET_MANIFEST", str(source))
    monkeypatch.setattr(supervisor, "ROOT", tmp_path)
    monkeypatch.setattr(supervisor.signal, "signal", lambda *_: None)
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("observe must not type"))
    instance.save(setup.target, setup.ledger)
    config_path = setup.runtime / "config.json"
    supervisor.atomic_json(config_path, setup.config)

    def resolve(*, environ, manifest):
        assert manifest.source_sha256 == expected
        # A later hash of the file must not supersede the bytes the loader parsed.
        source.write_bytes(original + b"# replaced after load\n")
        repo = SimpleNamespace(remotes=SimpleNamespace(origin=SimpleNamespace(
            url="https://github.com/CultureBotAI/TraitMech.git")))
        target = SimpleNamespace(path=setup.repo, open=lambda: repo)
        return SimpleNamespace(get_target=lambda _key: target)

    def use_fixture(config, *, stop_requested):
        instance.config = config
        instance.stop_requested = stop_requested
        return instance

    heartbeats = []
    write = instance.write

    def record(path, value):
        write(path, value)
        if path == setup.runtime / "heartbeat.json":
            heartbeats.append(json.loads(path.read_text()))

    monkeypatch.setattr(RepositorySettings, "from_environment", staticmethod(resolve))
    monkeypatch.setattr(instance, "write", record)
    monkeypatch.setattr(supervisor, "Supervisor", use_fixture)
    assert supervisor.main(["--config", str(config_path), "--observe"]) == 0
    assert [(beat["running"], beat.get("sweep_in_progress")) for beat in heartbeats] == [
        (True, True), (True, False), (False, None)]
    for beat in heartbeats:
        assert (beat.get("run_id"), beat.get("fleet_manifest_sha256")) == (setup.config["run_id"], expected)


def test_main_passes_signal_cancellation_to_supervisor(setup, monkeypatch):
    handlers = {}
    monkeypatch.setattr(supervisor.signal, "signal", lambda number, handler: handlers.setdefault(number, handler))
    monkeypatch.setattr(supervisor, "validate_config", lambda config: config)
    config_path = setup.runtime / "config.json"
    supervisor.atomic_json(config_path, setup.config)

    class SignalProbe:
        def __init__(self, config, *, stop_requested):
            self.runtime = Path(config["runtime_dir"])
            self.stop_requested = stop_requested

        def sweep(self, *, apply):
            assert not self.stop_requested()
            handlers[supervisor.signal.SIGTERM](supervisor.signal.SIGTERM, None)
            assert self.stop_requested()
            return {}

        def write(self, *args):
            pass

    monkeypatch.setattr(supervisor, "Supervisor", SignalProbe)
    assert supervisor.main(["--config", str(config_path), "--apply", "--loop", "--interval", "5"]) == 0


def test_fifo_artifact_is_rejected_promptly_in_fresh_process(setup):
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO regression requires Unix")
    fifo = setup.repo / "coverage.pipe"
    os.mkfifo(fifo)
    probe = """
import importlib.util,json,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location("reviewed_supervisor",sys.argv[1])
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(json.dumps(module.artifact_errors(
    {"artifact":sys.argv[2],"sha256":"a"*64},[Path(sys.argv[3])],"coverage")))
"""
    try:
        result = subprocess.run([sys.executable, "-c", probe, str(Path(supervisor.__file__).resolve()),
                                 str(fifo), str(setup.repo)], capture_output=True, text=True,
                                check=True, timeout=3)
    except subprocess.TimeoutExpired:
        pytest.fail("FIFO evidence blocked the supervisor waiting for a writer")
    assert "regular file" in json.loads(result.stdout)[0]


class CycleGitHubFixture(GitHubFixture):
    """Final-head trees are independent snapshots, so dirty/new reports fail."""
    def __init__(self, root):
        super().__init__()
        self.root = root
        self.tree = {}

    @staticmethod
    def blob(raw):
        return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

    def snapshot(self):
        self.tree = {str(path.relative_to(self.root)): self.blob(path.read_bytes())
                     for path in self.root.rglob("*") if path.is_file()}

    def __call__(self, args, **kwargs):
        if args[0] == "git" and args[3] in {"rev-parse", "hash-object"}:
            if args[3] == "rev-parse" and ":" in args[-1]:
                assert args[-1].split(":", 1)[0] == HEAD
                self.calls.append(args)
                return SimpleNamespace(stdout=self.tree.get(args[-1].split(":", 1)[1], ""), stderr="", returncode=0)
            if args[3] == "hash-object":
                self.calls.append(args)
                return SimpleNamespace(stdout=self.blob((self.root / args[-1]).read_bytes()), stderr="", returncode=0)
        return super().__call__(args, **kwargs)


@pytest.fixture
def cycle_setup(setup):
    from kg_microbe_workflows import LEGACY_PARENT_PATH as PARENT_PATH
    from kg_microbe_workflows import LEGACY_SCHEMA_PATH as SCHEMA_PATH
    from kg_microbe_workflows import stage_keys_for_version
    parent = __import__("yaml").safe_load(PARENT_PATH.read_text())
    profile = {"schema_version": "1.0.0", "profile_id": "traitmech-workflow", "profile_version": "1.0.0",
               "repository_key": "traitmech", "github_repository": "CultureBotAI/TraitMech",
               "parent": {"id": parent["id"], "version": parent["version"],
                          "sha256": hashlib.sha256(PARENT_PATH.read_bytes()).hexdigest(),
                          "schema_sha256": hashlib.sha256(SCHEMA_PATH.read_bytes()).hexdigest(),
                          "repository": "CultureBotAI/culturebotai-claw", "revision": HEAD},
               "adaptation_skill": ".claude/skills/example/SKILL.md",
               "stages": [{"stage": stage, "key": key, "goal_text": f"Use the canonical skill for stage {stage}",
                           "skill_paths": [".claude/skills/example/SKILL.md"], "applicability": "enabled"}
                          for stage, key in enumerate(stage_keys_for_version("1.0.0"), 1)]}
    path = setup.repo / "workflow/mech-workflow.yaml"
    path.parent.mkdir()
    path.write_text(json.dumps(profile))
    setup.target.update(workflow_profile_path=str(path), workflow_next_profile_path=str(path))
    setup.config.update(workflow_parent_path=str(PARENT_PATH), workflow_schema_path=str(SCHEMA_PATH))
    effective = supervisor.load_effective(setup.config, setup.target)
    setup.target.update(_workflow=effective, stages=effective["stages"])
    ledger = supervisor.new_ledger(setup.config, setup.target)
    ledger.update(adopted_goal=copy.deepcopy(GOAL), baseline_status="", baseline_head=HEAD)
    setup.ledger = ledger
    infra = setup.repo / "INFRA_TASKS.md"
    infra.write_text('# Infrastructure tasks\n\n<!-- mech-infra-tasks:start -->\n```yaml\nschema_version: "1.0.0"\ntasks: []\n```\n<!-- mech-infra-tasks:end -->\n')
    setup.receipt.update(schema_version=2, cycle=1, workflow_sha256=ledger["workflow"]["sha256"],
                         goal_outputs={"infra_tasks": {"path": "INFRA_TASKS.md", "sha256": hashlib.sha256(infra.read_bytes()).hexdigest()}})
    setup.remote = CycleGitHubFixture(setup.repo)
    setup.remote.snapshot()
    return setup


def write_goal_evidence(setup, ledger, *, findings=None, groups=None, infra_tasks=None):
    from kg_microbe_workflows import evidence_directory
    stage, cycle = ledger["stage"], ledger["cycle"]
    if stage == 6 and not ledger.get("infra_scope"):
        ledger["infra_scope"] = supervisor.freeze_infrastructure(setup.target)
    receipt = copy.deepcopy(setup.receipt)
    receipt.update(stage=stage, cycle=cycle, goal_identity=copy.deepcopy(ledger["adopted_goal"]),
                   workflow_sha256=ledger["workflow"]["sha256"])
    required_outputs = supervisor.stage_profile(setup.target, stage, ledger).get("required_outputs") or []
    if stage < 4 and not required_outputs:
        return receipt
    directory = evidence_directory(ledger["run_id"], cycle, stage, 1)
    artifacts = []
    for kind in sorted(set(required_outputs)):
        path = setup.repo / directory / (kind + ".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((setup.repo / "INFRA_TASKS.md").read_text() if kind == "infra_snapshot"
                        else f"{kind} evidence for cycle {cycle} stage {stage}\n")
        artifacts.append({"path": str(path.relative_to(setup.repo)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "kind": kind})
    data = {"schema_version": "1.0.0", "repository_key": setup.target["repository_key"], "github_repository": setup.target["github_repository"],
            "run_id": ledger["run_id"], "cycle": cycle, "stage": stage, "revision": 1,
            "outcome": "completed" if findings or groups or infra_tasks else "no_findings",
            "summary": "Bounded review evidence", "source_revision": HEAD, "artifacts": artifacts,
            "findings": findings or [], "groups": groups or [], "infra_tasks": infra_tasks or [],
            "carry_forward_ids": [item["finding_id"] for item in findings or [] if item["status"] != "resolved"]}
    previous = supervisor.previous_evidence(ledger, stage)
    if previous:
        data["previous_evidence"] = copy.deepcopy(previous["goal_evidence"])
    if stage >= 5:
        data["scope_frozen_at"] = ledger["infra_scope"]["frozen_at"] if stage == 6 else "2026-10-19T12:00:00Z"
    path = setup.repo / directory / "evidence.yaml"
    path.write_text(json.dumps(data))
    receipt["goal_outputs"]["goal_evidence"] = {"path": str(path.relative_to(setup.repo)),
                                                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    return receipt


def cycle_instance(setup, monkeypatch, send=lambda *_: "sent"):
    instance = make_instance(setup, monkeypatch, send)
    instance.runner = setup.remote
    return instance


def test_two_full_six_goal_cycles_keep_all_identity_and_closure_history(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    ledger = setup.ledger
    instance.save(setup.target, ledger)
    starts = []
    for expected_cycle in (1, 2):
        for expected_stage in range(1, 7):
            assert (ledger["cycle"], ledger["stage"]) == (expected_cycle, expected_stage)
            receipt = write_goal_evidence(setup, ledger)
            setup.remote.snapshot()
            supervisor.atomic_json(instance.directory(setup.target) / "completion.json", receipt)
            dashboard = instance.sweep(apply=False)
            assert dashboard["sessions"][0]["phase"] == "ready_to_dispatch"
            ledger = supervisor.read_json(instance.directory(setup.target) / "ledger.json")
            assert len(ledger["completed_stages"]) == (expected_cycle - 1) * 6 + expected_stage
            assert ledger["awaiting_goal"]
            decision = supervisor.decide(ledger, setup.observation)
            starts.append(decision["action_id"])
            action = instance.dispatch(setup.target, ledger, decision)
            assert action["state"] == "uncertain"
            setup.observation["goal_identity"]["start_step_index"] += 10
            setup.observation["native"]["current_goal"].update(
                start_step_index=setup.observation["goal_identity"]["start_step_index"],
                goal_text="new native objective " + action["marker"])
            record_native_input(setup, action, index=setup.observation["goal_identity"]["start_step_index"])
            instance.reconcile(setup.target, ledger, setup.observation)
            assert not ledger["awaiting_goal"]
            instance.save(setup.target, ledger)
    assert (ledger["cycle"], ledger["stage"]) == (3, 1)
    assert len(set(starts)) == 12
    assert len(list((instance.directory(setup.target) / "receipts").glob("cycle-*/stage-*.json"))) == 12
    index = supervisor.read_json(instance.directory(setup.target) / "verified-evidence-index.json")
    assert len(index["entries"]) == 6
    assert supervisor.previous_evidence(ledger, 4)["stage"] == 5


def test_old_cycle_actions_cannot_authorize_acceptance_repair_or_completion(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    ledger = setup.ledger
    before = supervisor.action_id(ledger, "finalize")
    ledger["cycle"] = 2
    ledger["actions"][before] = {"kind": "finalize", "stage": 1, "cycle": 1, "state": "accepted",
                                  "goal_identity": copy.deepcopy(GOAL), "marker": "old-marker",
                                  "reserved_epoch_ms": 0, "native_step_index": 1,
                                  "native_session_id": setup.target["native_session_id"]}
    setup.observation.update(goal_state="active")
    setup.target["allow_receipt_completion_override"] = True
    assert supervisor.action_id(ledger, "finalize") != before
    assert supervisor.decide(ledger, setup.observation)["action"] == "assess_and_finalize"
    with pytest.raises(supervisor.SupervisorError, match="not completed"):
        supervisor.completion_authority(setup.target, ledger, setup.observation)
    assert "action" not in supervisor.repair_decision(ledger, setup.observation, "missing proof")
    ledger.update(awaiting_goal=True)
    ledger["actions"][before].update(kind="start_goal", state="uncertain")
    setup.observation["goal_identity"]["start_step_index"] += 1
    setup.observation["native"]["current_goal"]["goal_text"] = "old-marker"
    instance.reconcile(setup.target, ledger, setup.observation)
    assert ledger["awaiting_goal"] and ledger["actions"][before]["state"] == "uncertain"


@pytest.mark.parametrize("cycle,stage", [(1, 5), (2, 2)])
def test_earlier_progress_is_stale_even_when_the_goal_changed(cycle_setup, monkeypatch, cycle, stage):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger.update(cycle=2, stage=3)
    progress = {key: setup.receipt[key] for key in ("run_id", "repository_key")}
    progress.update(cycle=cycle, stage=stage, goal_identity={"start_step_index": 99})
    supervisor.atomic_json(instance.directory(setup.target) / "progress.json", progress)
    assert instance.progress(setup.target, setup.ledger) == {
        "authority": "ignored", "stale": True, "error": f"progress.json is from cycle {cycle} stage {stage}",
    }


@pytest.mark.parametrize("changes", [
    {"run_id": "foreign"}, {"repository_key": "foreign"}, {"cycle": 3}, {"cycle": 2, "stage": 4},
    {"cycle": True}, {"stage": "1"}, {"cycle": 0}, {"stage": -1},
])
def test_foreign_future_or_invalid_progress_is_a_mismatch(cycle_setup, monkeypatch, changes):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger.update(cycle=2, stage=3)
    progress = {key: setup.receipt[key] for key in ("run_id", "repository_key", "cycle", "stage")}
    progress.update(changes)
    supervisor.atomic_json(instance.directory(setup.target) / "progress.json", progress)
    assert instance.progress(setup.target, setup.ledger) == {"authority": "ignored", "error": "progress identity mismatch"}


def test_old_cycle_receipt_and_progress_are_rejected(cycle_setup, monkeypatch):
    setup = cycle_setup
    setup.ledger["cycle"] = 2
    assert "receipt cycle mismatch" in supervisor.validate_receipt(setup.receipt, setup.ledger, setup.target, setup.runtime)
    instance = cycle_instance(setup, monkeypatch)
    progress = {key: setup.receipt[key] for key in ("run_id", "repository_key", "cycle", "stage", "goal_identity")}
    progress.update(phase="completed", updated_at=supervisor.now())
    supervisor.atomic_json(instance.directory(setup.target) / "progress.json", progress)
    assert instance.progress(setup.target, setup.ledger)["authority"] == "ignored"


def test_stage4_requires_real_versioned_review_outputs_but_may_leave_domain_findings(cycle_setup):
    setup = cycle_setup
    setup.ledger["stage"] = 4
    receipt = write_goal_evidence(setup, setup.ledger, findings=[{"finding_id": "trait-001", "status": "open", "summary": "A related trait defect"}])
    assert supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime) == []
    with pytest.raises(supervisor.SupervisorError, match="not versioned"):
        supervisor.verify_remote_receipt(receipt, setup.ledger, setup.target, setup.remote)
    setup.remote.snapshot()
    assert supervisor.verify_remote_receipt(receipt, setup.ledger, setup.target, setup.remote)["status"] == "merged"
    receipt["goal_outputs"].pop("goal_evidence")
    assert any("goal evidence" in error for error in supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime))


def test_stage5_requires_exact_frozen_review_and_real_closed_issue_fixes(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 4
    reviewed = write_goal_evidence(setup, setup.ledger, findings=[{"finding_id": "trait-001", "status": "open", "summary": "A related trait defect"}])
    ledger = instance.advance(setup.target, setup.ledger, reviewed, {"status": "merged"}, "native_completed")
    receipt = write_goal_evidence(setup, ledger)
    errors = supervisor.validate_receipt(receipt, ledger, setup.target, setup.runtime)
    assert any("disappeared" in error or "scope" in error for error in errors)
    from kg_microbe_workflows import evidence_directory
    artifact = evidence_directory(ledger["run_id"], 1, 5, 1) + "/validation.md"
    group = {"group_id": "related-traits", "summary": "Related trait defects", "finding_ids": ["trait-001"], "issue_url": "https://github.com/CultureBotAI/TraitMech/issues/23",
             "status": "resolved", "resolution_evidence": [artifact]}
    finding = {"finding_id": "trait-001", "status": "resolved", "summary": "Resolved trait defect", "carried_from": "trait-001",
               "group_id": group["group_id"], "issue_url": group["issue_url"]}
    receipt = write_goal_evidence(setup, ledger, findings=[finding], groups=[group])
    assert supervisor.validate_receipt(receipt, ledger, setup.target, setup.runtime) == []
    setup.remote.snapshot()
    assert supervisor.verify_remote_receipt(receipt, ledger, setup.target, setup.remote)["status"] == "merged"
    receipt["issues"] = []
    assert any("matching independently verified" in error for error in supervisor.validate_receipt(receipt, ledger, setup.target, setup.runtime))


def test_stage6_requires_frozen_infrastructure_plan_and_blocks_uncommitted_next_profile(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 6
    receipt = write_goal_evidence(setup, setup.ledger)
    assert supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime) == []
    setup.remote.snapshot()
    path = Path(setup.target["workflow_profile_path"])
    candidate = json.loads(path.read_text())
    candidate["stages"][0]["goal_text"] = "Evolved next-cycle objective"
    path.write_text(json.dumps(candidate))
    # A queued edit is not active-policy drift, and never changes this cycle.
    instance.check_workflow(setup.target, setup.ledger)
    assert supervisor.stage_profile(setup.target, 1, setup.ledger)["goal_text"] != candidate["stages"][0]["goal_text"]
    with pytest.raises(supervisor.SupervisorError, match="not committed"):
        instance.advance(setup.target, setup.ledger, receipt, {"status": "merged"}, "native_completed")
    assert setup.ledger["cycle"] == 1 and setup.ledger["completed_stages"] == []
    setup.remote.snapshot()
    advanced = instance.advance(setup.target, setup.ledger, receipt, {"status": "merged"}, "native_completed")
    assert advanced["cycle"] == 2 and supervisor.stage_profile(setup.target, 1, advanced)["goal_text"] == candidate["stages"][0]["goal_text"]
    assert setup.ledger["workflow"] != advanced["workflow"]


def test_migration_preserves_native_goal_and_old_receipts_but_handoff_is_not_completion(cycle_setup, monkeypatch):
    setup = cycle_setup
    legacy_target = {key: value for key, value in setup.target.items() if key != "_workflow"}
    legacy = supervisor.new_ledger(setup.config, legacy_target)
    legacy.update(adopted_goal=copy.deepcopy(GOAL), stage=4,
                  actions={"original": {"kind": "finalize", "state": "uncertain", "stage": 4,
                                    "marker": "original-marker", "reserved_epoch_ms": 1,
                                    "native_session_id": setup.target["native_session_id"]}},
                  completed_stages=[{"stage": 1, "receipt_sha256": "a" * 64}])
    review = setup.repo / "migration-review.md"
    review.write_text("Independent migration review preserves native identity and history.\n")
    setup.target["workflow_migration"] = {"ledger_sha256": supervisor.digest(legacy), "goal_identity": dict(GOAL),
        "reviewed_by": "offline-reviewer", "reason": "Adopt the authorized six-stage workflow",
        "review": {"artifact": str(review), "sha256": hashlib.sha256(review.read_bytes()).hexdigest()}}
    migrated = supervisor.migrate_ledger(legacy, setup.target, setup.target["_workflow"])
    assert migrated["adopted_goal"] == legacy["adopted_goal"] and migrated["stage"] == 4
    assert migrated["actions"]["original"]["state"] == "uncertain"
    assert migrated["completed_stages"][0]["receipt_sha256"] == "a" * 64
    decision = supervisor.decide(migrated, setup.observation)
    assert decision["action"] == "policy_update"
    instance = cycle_instance(setup, monkeypatch)
    instance.check_workflow(setup.target, migrated)
    action = instance.dispatch(setup.target, migrated, decision)
    Path(setup.config["history_path"]).write_text(json.dumps({"workspace": setup.target["root"],
        "conversationId": setup.target["native_session_id"], "timestamp": action["reserved_epoch_ms"] + 1,
        "display": action["marker"]}) + "\n")
    record_native_input(setup, action)
    instance.reconcile(setup.target, migrated, setup.observation)
    assert not migrated["policy_notification_required"]
    setup.observation["goal_state"] = "active"
    setup.target["allow_receipt_completion_override"] = True
    with pytest.raises(supervisor.SupervisorError, match="not completed"):
        supervisor.completion_authority(setup.target, migrated, setup.observation)
    invalid = copy.deepcopy(legacy)
    invalid["adopted_goal"]["start_step_index"] += 1
    with pytest.raises(supervisor.SupervisorError, match="exact reviewed"):
        supervisor.migrate_ledger(invalid, setup.target, setup.target["_workflow"])


def test_cycle_pin_and_core_source_drift_fail_closed(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    instance.check_workflow(setup.target, setup.ledger)
    path = instance.directory(setup.target) / "effective-workflow.json"
    snapshot = supervisor.read_json(path)
    snapshot["effective"]["stages"][0]["goal_text"] = "tampered runtime instructions"
    supervisor.atomic_json(path, snapshot)
    with pytest.raises(supervisor.SupervisorError, match="snapshot changed"):
        instance.check_workflow(setup.target, setup.ledger)
    path.unlink()
    core = setup.repo / "core.yaml"
    core.write_text("original core")
    setup.ledger["workflow"]["effective"]["sources"] = [{"path": str(core), "sha256": hashlib.sha256(core.read_bytes()).hexdigest(), "kind": "schema"}]
    setup.ledger["workflow"]["sha256"] = supervisor.digest(setup.ledger["workflow"]["effective"])
    core.write_text("unreviewed changed core")
    with pytest.raises(supervisor.SupervisorError, match="hash mismatch"):
        instance.check_workflow(setup.target, setup.ledger)


def test_semantically_equal_rewritten_review_manifest_cannot_replace_verified_source(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 4
    reviewed = write_goal_evidence(setup, setup.ledger)
    ledger = instance.advance(setup.target, setup.ledger, reviewed, {"status": "merged"}, "native_completed")
    receipt = write_goal_evidence(setup, ledger)
    manifest = setup.repo / receipt["goal_outputs"]["goal_evidence"]["path"]
    data = json.loads(manifest.read_text())
    original = setup.repo / data["previous_evidence"]["path"]
    alternate = original.parent / "rewritten-evidence.yaml"
    alternate.write_text(json.dumps(json.loads(original.read_text()), indent=2))
    data["previous_evidence"] = {"path": str(alternate.relative_to(setup.repo)), "sha256": hashlib.sha256(alternate.read_bytes()).hexdigest()}
    manifest.write_text(json.dumps(data))
    receipt["goal_outputs"]["goal_evidence"]["sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert supervisor.validate_receipt(receipt, ledger, setup.target, setup.runtime), "Rewritten evidence must not replace the verified manifest"


def test_stage6_cannot_replace_frozen_notebook_with_later_empty_scope(cycle_setup):
    setup = cycle_setup
    setup.ledger["stage"] = 6
    notebook = setup.repo / "INFRA_TASKS.md"
    notebook.write_text(notebook.read_text().replace("tasks: []", 'tasks:\n- task_id: upgrade-a\n  summary: Upgrade required validator\n  status: note'))
    setup.ledger["infra_scope"] = supervisor.freeze_infrastructure(setup.target)
    notebook.write_text(notebook.read_text().split("<!-- mech-infra-tasks:start -->")[0] +
                        '<!-- mech-infra-tasks:start -->\n```yaml\nschema_version: "1.0.0"\ntasks: []\n```\n<!-- mech-infra-tasks:end -->\n')
    setup.receipt["goal_outputs"]["infra_tasks"]["sha256"] = hashlib.sha256(notebook.read_bytes()).hexdigest()
    receipt = write_goal_evidence(setup, setup.ledger)
    assert any("supervisor-frozen" in error for error in supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime))


def test_stage6_freeze_is_prepared_before_transition_and_survives_restart(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 4
    reviewed = write_goal_evidence(setup, setup.ledger)
    stage5 = instance.advance(setup.target, setup.ledger, reviewed, {"status": "merged"}, "native_completed")
    resolution = write_goal_evidence(setup, stage5)
    advanced = instance.advance(setup.target, stage5, resolution, {"status": "merged"}, "native_completed")
    scope = advanced["infra_scope"]
    assert scope["sha256"] == hashlib.sha256((setup.repo / "INFRA_TASKS.md").read_bytes()).hexdigest()
    instance.save(setup.target, advanced)
    restored = supervisor.read_json(instance.directory(setup.target) / "ledger.json")
    assert restored["infra_scope"] == scope
    assert supervisor.read_json(instance.directory(setup.target) / "cycles/cycle-000001/infra-scope.json") == scope


def test_only_exact_migrated_current_stage_accepts_old_receipt(cycle_setup):
    setup = cycle_setup
    setup.ledger["legacy_receipt_stage"] = 1
    receipt = copy.deepcopy(setup.receipt)
    receipt["schema_version"] = 1
    for key in ("cycle", "workflow_sha256", "goal_outputs"):
        receipt.pop(key)
    assert supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime) == []
    setup.ledger["cycle"] = 2
    assert supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime)
    setup.ledger.update(cycle=1, stage=4, legacy_receipt_stage=4)
    receipt["stage"] = 4
    assert any("goal evidence" in error for error in supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime))


def test_cancelled_migrated_goal_never_receives_policy_handoff(cycle_setup):
    cycle_setup.ledger["policy_notification_required"] = True
    cycle_setup.observation["goal_state"] = "cancelled"
    assert supervisor.decide(cycle_setup.ledger, cycle_setup.observation)["phase"] == "blocked"


def test_restart_uses_pinned_cycle_while_next_profile_is_being_edited(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    instance.save(setup.target, setup.ledger)
    instance.check_workflow(setup.target, setup.ledger)
    Path(setup.target["workflow_profile_path"]).write_text("unfinished: [")
    monkeypatch.setattr(supervisor, "ROOT", setup.runtime.parents[1])
    loaded = supervisor.validate_config(copy.deepcopy(setup.config), resolve_repositories=False)
    assert loaded["targets"][0]["_workflow"] == setup.ledger["workflow"]["effective"]
    restored = supervisor.Supervisor(loaded, native=SimpleNamespace(), notifier=SimpleNamespace(), runner=setup.remote)
    restored.check_workflow(loaded["targets"][0], setup.ledger)
    setup.ledger["stage"] = 6
    receipt = write_goal_evidence(setup, setup.ledger)
    with pytest.raises(ValueError, match="invalid workflow YAML"):
        restored.advance(setup.target, setup.ledger, receipt, {"status": "merged"}, "native_completed")
    assert setup.ledger["cycle"] == 1


def test_nonregular_runtime_input_cannot_block_the_fleet(cycle_setup):
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO regression requires Unix")
    fifo = cycle_setup.runtime / "runtime-input.json"
    os.mkfifo(fifo)
    probe = '''
import importlib.util,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location("supervisor",sys.argv[1])
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
try:
    module.read_json(Path(sys.argv[2]))
except module.SupervisorError as error:
    print(str(error))
'''
    try:
        result = subprocess.run([sys.executable, "-c", probe, str(Path(supervisor.__file__).resolve()), str(fifo)],
                                capture_output=True, text=True, check=True, timeout=3)
    except subprocess.TimeoutExpired:
        pytest.fail("runtime FIFO blocked the fleet")
    assert "regular file" in result.stdout


def test_migrated_pending_next_goal_is_reconciled_without_new_identifier_resend(cycle_setup, monkeypatch):
    setup = cycle_setup
    ledger = setup.ledger
    ledger.update(stage=2, awaiting_goal=True)
    ledger["actions"]["old-v1-identifier"] = {"kind": "start_goal", "stage": 2, "cycle": 1,
        "state": "uncertain", "marker": "MECH-WORKFLOW-old-v1-identifier", "reserved_epoch_ms": 1,
        "native_session_id": setup.target["native_session_id"]}
    assert supervisor.decide(ledger, setup.observation)["phase"] == "awaiting_native_acceptance"
    setup.observation["goal_identity"]["start_step_index"] += 1
    setup.observation["native"]["current_goal"].update(
        start_step_index=setup.observation["goal_identity"]["start_step_index"],
        goal_text="already started MECH-WORKFLOW-old-v1-identifier")
    instance = cycle_instance(setup, monkeypatch)
    record_native_input(setup, ledger["actions"]["old-v1-identifier"], index=setup.observation["goal_identity"]["start_step_index"])
    instance.reconcile(setup.target, ledger, setup.observation)
    assert not ledger["awaiting_goal"]
    assert ledger["actions"]["old-v1-identifier"]["state"] == "accepted"


def test_cycle_activation_rechecks_candidate_github_repository(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 6
    receipt = write_goal_evidence(setup, setup.ledger)
    path = Path(setup.target["workflow_profile_path"])
    candidate = json.loads(path.read_text())
    candidate["github_repository"] = "DifferentOwner/DifferentMech"
    path.write_text(json.dumps(candidate))
    setup.remote.snapshot()
    with pytest.raises(supervisor.SupervisorError, match="repository identity"):
        instance.advance(setup.target, setup.ledger, receipt, {"status": "merged"}, "native_completed")
    assert setup.ledger["cycle"] == 1 and setup.ledger["completed_stages"] == []


def test_no_change_resolution_still_checks_deferred_issue_is_real_and_open(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 4
    reviewed = write_goal_evidence(setup, setup.ledger,
        findings=[{"finding_id": "trait-001", "status": "open", "summary": "Needs additional evidence"}])
    ledger = instance.advance(setup.target, setup.ledger, reviewed, {"status": "merged"}, "native_completed")
    group = {"group_id": "related-traits", "summary": "Related evidence gaps", "finding_ids": ["trait-001"],
             "issue_url": "https://github.com/CultureBotAI/TraitMech/issues/23", "status": "deferred",
             "disposition": "Await primary evidence"}
    finding = {"finding_id": "trait-001", "summary": "Needs additional evidence", "status": "deferred",
               "disposition": group["disposition"], "group_id": group["group_id"], "issue_url": group["issue_url"],
               "carried_from": "trait-001"}
    receipt = write_goal_evidence(setup, ledger, findings=[finding], groups=[group])
    receipt.update(status="no_changes", pr=None, issues=[], no_changes={"head_sha": HEAD,
        "explanation": "The exact evidence was already committed", "no_goal_owned_changes": True, "no_open_goal_pr": True})
    setup.remote.snapshot()
    assert supervisor.validate_receipt(receipt, ledger, setup.target, setup.runtime) == []
    setup.remote.issue = {"state": "closed"}
    with pytest.raises(supervisor.SupervisorError, match="must remain open"):
        supervisor.verify_remote_receipt(receipt, ledger, setup.target, setup.remote)
    setup.remote.issue = {"state": "open", "pull_request": {}}
    with pytest.raises(supervisor.SupervisorError, match="must remain open"):
        supervisor.verify_remote_receipt(receipt, ledger, setup.target, setup.remote)
    setup.remote.issue = {"state": "open"}
    assert supervisor.verify_remote_receipt(receipt, ledger, setup.target, setup.remote)["status"] == "no_changes"
    assert any("/issues/23" in args[-1] for args in setup.remote.calls)


def test_previous_review_payload_cannot_be_overwritten_before_resolution(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 4
    reviewed = write_goal_evidence(setup, setup.ledger)
    ledger = instance.advance(setup.target, setup.ledger, reviewed, {"status": "merged"}, "native_completed")
    receipt = write_goal_evidence(setup, ledger)
    old = ledger["completed_stages"][-1]["goal_evidence_snapshot"]["artifacts"][0]
    (setup.repo / old["path"]).write_text("Overwritten immutable report\n")
    setup.remote.snapshot()
    assert any("archived workflow evidence" in error for error in supervisor.validate_receipt(receipt, ledger, setup.target, setup.runtime))
    with pytest.raises(supervisor.SupervisorError, match="archived workflow evidence"):
        supervisor.verify_remote_receipt(receipt, ledger, setup.target, setup.remote)


def test_later_cycle_closure_retains_prior_infrastructure_payloads_in_git(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 6
    closed = write_goal_evidence(setup, setup.ledger)
    setup.remote.snapshot()
    ledger = instance.advance(setup.target, setup.ledger, closed, {"status": "merged"}, "native_completed")
    receipt = write_goal_evidence(setup, ledger)
    old = ledger["completed_stages"][-1]["goal_evidence_snapshot"]["artifacts"][0]
    assert old["path"] in setup.remote.tree
    setup.remote.tree.pop(old["path"])
    with pytest.raises(supervisor.SupervisorError, match="not versioned"):
        supervisor.verify_remote_receipt(receipt, ledger, setup.target, setup.remote)


def test_parent_strengthened_early_stage_outputs_are_required(cycle_setup):
    setup = cycle_setup
    effective = setup.ledger["workflow"]["effective"]
    effective["stages"][0]["required_outputs"] = ["validation"]
    setup.ledger["workflow"]["sha256"] = supervisor.digest(effective)
    receipt = copy.deepcopy(setup.receipt)
    receipt["workflow_sha256"] = setup.ledger["workflow"]["sha256"]
    assert "goal_evidence" in supervisor.receipt_template(setup.ledger, setup.target)["goal_outputs"]
    assert any("goal evidence" in error for error in supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime))
    receipt = write_goal_evidence(setup, setup.ledger)
    assert supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime) == []
    path = setup.repo / receipt["goal_outputs"]["goal_evidence"]["path"]
    data = json.loads(path.read_text())
    data["artifacts"] = []
    path.write_text(json.dumps(data))
    receipt["goal_outputs"]["goal_evidence"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert any("required" in error for error in supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime))


def test_local_candidate_cannot_relabel_canonical_parent_provenance(cycle_setup, monkeypatch):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 6
    receipt = write_goal_evidence(setup, setup.ledger)
    path = Path(setup.target["workflow_profile_path"])
    profile = json.loads(path.read_text())
    profile["parent"]["revision"] = "d" * 40
    path.write_text(json.dumps(profile))
    setup.remote.snapshot()
    with pytest.raises(supervisor.SupervisorError, match="parent provenance"):
        instance.advance(setup.target, setup.ledger, receipt, {"status": "merged"}, "native_completed")
    assert setup.ledger["cycle"] == 1


@pytest.mark.parametrize("damage", ["untracked", "overwritten"])
def test_early_stage_preserves_superseded_ancestors_of_archived_infrastructure(cycle_setup, monkeypatch, damage):
    setup = cycle_setup
    instance = cycle_instance(setup, monkeypatch)
    setup.ledger["stage"] = 6
    receipt = write_goal_evidence(setup, setup.ledger)
    first_ref = copy.deepcopy(receipt["goal_outputs"]["goal_evidence"])
    first = json.loads((setup.repo / first_ref["path"]).read_text())
    second = copy.deepcopy(first)
    second.update(revision=2, supersedes_evidence=first_ref)
    for artifact in second["artifacts"]:
        original = setup.repo / artifact["path"]
        artifact["path"] = artifact["path"].replace("revision-0001/", "revision-0002/")
        destination = setup.repo / artifact["path"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(original.read_bytes())
    second_path = setup.repo / first_ref["path"].replace("revision-0001/", "revision-0002/")
    second_path.write_text(json.dumps(second))
    receipt["goal_outputs"]["goal_evidence"] = {"path": str(second_path.relative_to(setup.repo)),
                                                "sha256": hashlib.sha256(second_path.read_bytes()).hexdigest()}
    assert supervisor.validate_receipt(receipt, setup.ledger, setup.target, setup.runtime) == []
    setup.remote.snapshot()
    ledger = instance.advance(setup.target, setup.ledger, receipt, {"status": "merged"}, "native_completed")
    early = write_goal_evidence(setup, ledger)
    assert "goal_evidence" not in early["goal_outputs"]
    ancestor = first["artifacts"][0]["path"]
    if damage == "untracked":
        setup.remote.tree.pop(ancestor)
    else:
        (setup.repo / ancestor).write_text("Overwritten superseded infrastructure report\n")
        setup.remote.snapshot()
    with pytest.raises(supervisor.SupervisorError, match="not versioned|archived workflow evidence"):
        supervisor.verify_remote_receipt(early, ledger, setup.target, setup.remote)


def test_compacting_conversation_counts_as_busy():
    screen = (
        "Earlier output\n"
        "✻ Compacting conversation... (esc to interrupt · 19s)\n"
        "────────────────────────\n>\n────────────────────────\n"
        "  ? for shortcuts                                         Gemini 3.1 Pro (High)\n"
    )
    assert supervisor.terminal_busy_reason(screen) == "busy, background, or queued terminal state"
    quiet_compaction = screen.replace("(esc to interrupt · 19s)", "(19s)")
    assert supervisor.terminal_busy_reason(quiet_compaction) == "busy, background, or queued terminal state"


@pytest.mark.parametrize("screen", [
    # ttys020 (communitymech): duplicate > below footer and missing top border
    "────────────────────────────────────────\n>\n────────────────────────────────────────\n? for shortcuts                                            Gemini 4 Argon · high\n>\n────────────────────────────────────────\nesc to cancel                                              Gemini 4 Argon · high\n",
    # ttys021 / ttys025 (culturemech / mediaingredientmech): missing bottom border (blank line after >)
    "────────────────────────────────────────\n>\n\n? for shortcuts                                            Gemini 4 Argon · high\n\n",
    # ttys022 (dufmech): overwritten top border and blank line after >
    "──────wrote completion.json.                                               ─────\n>\n\nesc to cancel                                              Gemini 4 Argon · high\n\n\n? for shortcuts\n",
    # ttys024 / ttys027 (habitatmech / pathwaymech): duplicate > line and missing bottom border
    "────────────────────────────────────────\n>\n>\n? for shortcuts                                            Gemini 4 Argon · high\nesc to cancel                                              Gemini 4 Argon · high\n",
    # ttys026 (naturalproductmech): missing top border (blank line before >)
    "⣟  Generating...\n\n>\n────────────────────────────────────────\nesc to cancel                                              Gemini 4 Argon · high\n? for shortcuts\n",
    # Missing top border with earlier submitted user prompt and assistant output in scrollback
    "────────────────────────────────────────\n> /goal earlier submitted prompt\n● Explored 3 files\n⣟  Generating...\n\n>\n────────────────────────────────────────\nesc to cancel                                              Gemini 4 Argon · high\n? for shortcuts\n",
    # Leftover esc to cancel on its own line in footer
    "────────────────────────\n>\n────────────────────────\n  esc to cancel\n  ? for shortcuts                                         Gemini 3.1 Pro (High)\n",
    # ttys020 (communitymech): response text spliced onto composer > line with old > in scrollback (composer-too-far-from-footer)
    ">\nEarlier output\n" + "\n".join(f"line {i}" for i in range(15)) + "\n────────────────────────────────────────────────────────────────────────────────\nNothing to commit, working tree clean); wrote completion receipt.   > 2052` merged at `2026-10-22T01:02:13Z`\n────────────────────────────────────────────────────────────────────────────────\n  ? for shortcuts                                         Gemini 3.1 Pro (High)\n",
    # Response text spliced onto composer > line without any prior > in scrollback (no-empty-composer)
    "Earlier output\n────────────────────────────────────────────────────────────────────────────────\nNothing to commit, working tree clean); wrote completion receipt.   > 2052` merged at `2026-10-22T01:02:13Z`\n────────────────────────────────────────────────────────────────────────────────\n  ? for shortcuts                                         Gemini 3.1 Pro (High)\n",
    # Response text spliced onto composer > line with stale > within 9 lines of bottom above top border
    ">\nEarlier output\n────────────────────────────────────────────────────────────────────────────────\nNothing to commit, working tree clean); wrote completion receipt.   > 2052` merged at `2026-10-22T01:02:13Z`\n────────────────────────────────────────────────────────────────────────────────\n  ? for shortcuts                                         Gemini 3.1 Pro (High)\n",
])
def test_confirmed_display_corruption_accepts_distorted_idle_composers(screen):
    assert supervisor.confirmed_display_corruption(screen) is True


@pytest.mark.parametrize("screen", [
    # Healthy idle composer
    "Earlier output\n────────────────────────\n>\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # Single-line unsent user draft (ttys017 AntibioticMech)
    "────────────────────────────────────────\n> /goal review all records and add uniprot protein examples espcially for gene\n    or protein elements of causal graphs. make a claude skill for this\n────────────────────────────────────────\n                                                           Gemini 4 Argon · high\n",
    # Single-line unsent user draft with old > in scrollback (composer-too-far-from-footer)
    ">\n" + "\n".join(f"line {i}" for i in range(15)) + "\n────────────────────────────────────────\n> /goal continue unfinished stage\n────────────────────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # Multi-line unsent draft with trailing empty >
    "────────────────────────\n> first draft line\n>\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # 5+ line multi-line unsent draft ending with a trailing empty > (first draft line > 4 lines above >)
    "────────────────────────\n> first draft line\n  second line\n  third line\n  fourth line\n  fifth line\n>\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # 5+ line multi-line unsent draft with a blank line before trailing empty >
    "────────────────────────\n> first draft line\n  second line\n  third line\n  fourth line\n  fifth line\n\n>\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # Long multi-line unsent draft whose final continuation line contains " > " above bottom border
    "────────────────────────\n> first draft line\n  second line\n  third line\n  fourth line\n  fifth line\n  sixth line with > token\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # Continuation text below >
    "────────────────────────\n>\nunsubmitted second line\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # Approval / feedback menu
    "────────────────────────\n>\n────────────────────────\nHow's the CLI experience so far?\n1. Good\n2. Fine\n  Gemini 3.1 Pro (High)\n",
    # Native inline bash approval prompt above a missing-border composer
    " ┃ self needs approval for Bash\n ┃ ────────────────────────────────────────\n ┃ ● Bash(git status)\n ┃ ctrl+k approve · alt+j manage\n────────────────────────────────────────\n>\n\n  ? for shortcuts  Gemini 4 Argon · high\n",
    # Native inline bash approval prompt where ctrl+k row is blanked and header is > 4 lines above >
    " ┃ self needs approval for Bash\n ┃ ────────────────────────────────────────\n ┃ ● Bash(git status\n ┃   --short\n ┃   --branch)\n ┃\n────────────────────────────────────────\n>\n\n  ? for shortcuts  Gemini 4 Argon · high\n",
    # Multi-line native inline approval header above composer without ┃ on bottom rows
    "  self needs approval for Bash\n  ● Bash(git diff\n    --stat\n    origin/main\n    HEAD)\n────────────────────────────────────────\n>\n\n  ? for shortcuts  Gemini 4 Argon · high\n",
    # Spliced composer line mentioning Gemini on the prompt line itself but missing Gemini footer below
    "────────────────────────\nChecked Gemini 3.1 Pro output   > trailing text\n────────────────────────\n  ? for shortcuts\n",
    # Busy / compacting state
    "✻ Compacting conversation...\n>\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # Busy background task state on a spliced composer line
    "● 1 background task running\n────────────────────────\nNothing to commit   > 2052\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
    # Non-border text around >
    "not a border\n>\nnot a border\n  ? for shortcuts  Gemini 3.1 Pro (High)\n",
])
def test_confirmed_display_corruption_rejects_healthy_drafts_menus_and_busy(screen):
    assert supervisor.confirmed_display_corruption(screen) is False


def test_observe_redraws_confirmed_corruption_only_when_allowed(setup, monkeypatch):
    distorted = "  Committed d843d7b.\n>\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n"
    healthy = "  Committed d843d7b.\n────────────────────────\n>\n────────────────────────\n  ? for shortcuts  Gemini 3.1 Pro (High)\n"
    cache_path = setup.runtime / "conversations.json"
    cache_path.write_text(json.dumps({str(setup.repo.resolve()): setup.target["native_session_id"]}))
    setup.config["conversation_cache_path"] = str(cache_path)
    setup.config["conversation_dir"] = str(setup.runtime / "conversations")
    calls = []

    def fake_jxa(source, payload):
        calls.append((source, payload))
        if source == notifier.SNAPSHOT_JS:
            return json.dumps({"tabs": [{"window": 1, "tab": 1, "tty": setup.target["tty"], "screen": distorted}], "warnings": []})
        if source == supervisor.REDRAW_JS:
            return json.dumps({"status": "redrawn", "rows": 22, "restoredRows": 22, "screen": healthy})
        raise AssertionError("unexpected JXA call")

    notifier = SimpleNamespace(
        SNAPSHOT_JS="snapshot",
        live_process=lambda pid: {"pid": pid, "tty": setup.target["tty"], "identity": setup.target["process_identity"]},
        process_cwd=lambda pid: setup.repo.resolve(),
        foreground=lambda pid, tty: True,
        jxa=fake_jxa,
        composer_reason=supervisor.import_file(Path(__file__).parents[1] / "scripts/mech_session_terminal.py", "t").composer_reason,
    )
    native = SimpleNamespace(inspect=lambda root, sid: {
        "conversation_id": sid,
        "native_execution_state": "idle_candidate",
        "current_goal": {**GOAL, "state": "completed", "goal_text": "goal"},
    })
    gh = GitHubFixture()
    def runner(args, **kw):
        if args[0] == "/bin/ps":
            return SimpleNamespace(stdout=f"{setup.target['pid']} agy\n", stderr="", returncode=0)
        return gh(args, **kw)

    instance = supervisor.Supervisor(setup.config, native=native, notifier=notifier, runner=runner)
    obs_readonly = instance.observe(setup.target, fresh=True, allow_redraw=False)
    assert obs_readonly["ready"] is False
    assert obs_readonly["readiness_reason"] == "missing-composer-borders"
    assert len(calls) == 1

    obs_redraw = instance.observe(setup.target, fresh=True, allow_redraw=True)
    assert obs_redraw["ready"] is True
    assert obs_redraw["readiness_reason"] is None
    assert obs_redraw["redraw"] == {"status": "redrawn", "rows": 22, "restored_rows": 22}
    assert len(calls) == 3


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is needed to execute JXA scripts offline")
def test_send_js_and_redraw_js_use_history_tail_and_restore_rows(setup):
    harness = r'''
    let sent = [];
    let currentRows = 22;
    let historyText = "X".repeat(70000) + "\nexpected tail";
    let refreshedText = "X".repeat(70000) + "\nrefreshed tail";
    let didBump = false;
    global.delay = () => {};
    const tabObj = {
        tty: () => "/dev/ttys030",
        contents: () => "stale scrolled viewport",
        history: () => (didBump ? refreshedText : historyText),
        numberOfRows: () => currentRows,
    };
    Object.defineProperty(tabObj, "numberOfRows", {
        get: () => () => currentRows,
        set: (val) => {
            if (val === 23) didBump = true;
            currentRows = val;
        },
    });
    global.Application = name => {
        if (name === "Terminal") {
            return {
                windows: () => [{id: () => 1, tabs: () => [tabObj]}],
                doScript: (msg) => { sent.push(msg); },
            };
        }
        return {
            includeStandardAdditions: false,
            doShellScript: (cmd) => {
                if (cmd.includes("lstart=")) return "1234 ttys030 Mon Oct 19 10:00:00 2026 agy";
                if (cmd.includes("lsof")) return "p1234\nn/repo/TraitMech";
                if (cmd.includes("pgid=")) return "1234 1234";
                throw Error("unexpected cmd: " + cmd);
            },
        };
    };
    global.Application.currentApplication = () => global.Application("System");
    '''
    payload = {
        "window": 1, "tab": 1, "tty": "/dev/ttys030", "pid": 1234,
        "identity": "1234 ttys030 Mon Oct 19 10:00:00 2026 agy",
        "cwd": "/repo/TraitMech",
        "screen": ("X" * 64000)[-64000 + len("\nexpected tail"):] + "\nexpected tail",
        "message": "hello world",
    }
    send_prog = harness + supervisor.SEND_JS + f"\nconst out = run([JSON.stringify({json.dumps(payload)})]); process.stdout.write(JSON.stringify({{out, sent}}));"
    res = json.loads(subprocess.run(["node", "-e", send_prog], text=True, capture_output=True, check=True).stdout)
    assert res["out"] == "sent" and res["sent"] == ["hello world"]

    mismatch_payload = {**payload, "screen": "stale scrolled viewport"}
    mismatch_prog = harness + supervisor.SEND_JS + f"\nconst out = run([JSON.stringify({json.dumps(mismatch_payload)})]); process.stdout.write(JSON.stringify({{out, sent}}));"
    res_mismatch = json.loads(subprocess.run(["node", "-e", mismatch_prog], text=True, capture_output=True, check=True).stdout)
    assert res_mismatch["out"] == "screen-changed" and res_mismatch["sent"] == []

    redraw_prog = harness + supervisor.REDRAW_JS + f"\nconst out = JSON.parse(run([JSON.stringify({json.dumps(payload)})])); process.stdout.write(JSON.stringify({{out, currentRows}}));"
    res_redraw = json.loads(subprocess.run(["node", "-e", redraw_prog], text=True, capture_output=True, check=True).stdout)
    assert res_redraw["out"]["status"] == "redrawn"
    assert res_redraw["out"]["rows"] == 22
    assert res_redraw["out"]["restoredRows"] == 22
    assert res_redraw["currentRows"] == 22
    assert res_redraw["out"]["screen"].endswith("\nrefreshed tail")



def test_transport_return_without_native_input_is_uncertain_and_not_retried(setup, monkeypatch):
    calls = []
    instance = make_instance(setup, monkeypatch, lambda *args: calls.append(args) or "sent")
    action = instance.dispatch(setup.target, setup.ledger, supervisor.decide(setup.ledger, setup.observation))
    assert action["state"] == "uncertain"
    assert action["message_sha256"] == hashlib.sha256(action["message"].encode()).hexdigest()
    assert "action" not in supervisor.decide(setup.ledger, setup.observation)
    assert len(calls) == 1


@pytest.mark.parametrize("invalid", [None, "partial", "different", "duplicate", "old_step", "old_time",
    "naive_time", "wrong_conversation", "wrong_workspace", "goal_changed", "bounded_out", "message_changed",
    "pending_duplicate", "queued_duplicate", "unknown_duplicate", "unsupported_shape",
    "missing_time_duplicate", "old_time_duplicate", "naive_time_duplicate"])
def test_exact_native_input_required_for_delivery_acceptance(setup, monkeypatch, invalid):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    action = {"state": "uncertain", "stage": 1, "kind": "finalize", "marker": "MECH-WORKFLOW-test",
              "reserved_epoch_ms": 100, "native_session_id": setup.target["native_session_id"],
              "message": "[MECH-WORKFLOW-test] complete the whole authorized instruction", "native_step_index": 20,
              "goal_identity": copy.deepcopy(GOAL)}
    setup.ledger["actions"]["test"] = action
    entry = record_native_input(setup, action)
    native = setup.observation["native"]
    if invalid in {"partial", "different"}:
        text = action["message"][:-12] if invalid == "partial" else "Quote " + action["message"]
        entry.update(text_sha256=hashlib.sha256(text.encode()).hexdigest(), text_length=len(text))
    elif invalid == "duplicate":
        native["user_input_evidence"]["inputs"].append({**entry, "step_index": 22})
    elif invalid in {"pending_duplicate", "queued_duplicate", "unknown_duplicate"}:
        native["user_input_evidence"]["inputs"].append({**entry, "step_index": 22,
            "status_number": {"pending_duplicate": 1, "queued_duplicate": 11, "unknown_duplicate": 99}[invalid]})
    elif invalid in {"missing_time_duplicate", "old_time_duplicate", "naive_time_duplicate"}:
        duplicate = {**entry, "step_index": 22}
        duplicate["created_at"] = {"missing_time_duplicate": None,
            "old_time_duplicate": "1970-01-01T00:00:00+00:00",
            "naive_time_duplicate": "1970-01-01T00:00:01"}[invalid]
        native["user_input_evidence"]["inputs"].append(duplicate)
    elif invalid == "unsupported_shape":
        entry["supported_input_shape"] = False
    elif invalid == "old_step":
        entry["step_index"] = 20
    elif invalid == "old_time":
        entry["created_at"] = "1970-01-01T00:00:00+00:00"
    elif invalid == "naive_time":
        entry["created_at"] = "1970-01-01T00:00:01"
    elif invalid == "wrong_conversation":
        native["conversation_id"] = "other"
    elif invalid == "wrong_workspace":
        native["root"] = "/other/repository"
    elif invalid == "goal_changed":
        setup.observation["goal_identity"]["start_step_index"] += 1
    elif invalid == "bounded_out":
        native["user_input_evidence"]["truncated"] = True
    elif invalid == "message_changed":
        action["message_sha256"] = "f" * 64
    # Even an exact history display cannot compensate for an invalid native input.
    Path(setup.config["history_path"]).write_text(json.dumps({"workspace": setup.target["root"],
        "conversationId": setup.target["native_session_id"], "timestamp": 101, "display": action["message"]}) + "\n")
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    assert action["state"] == ("accepted" if invalid is None else "uncertain")
    if invalid is None:
        accepted = copy.deepcopy(action)
        instance.reconcile(setup.target, setup.ledger, setup.observation)
        assert action == accepted  # no repeated rewriting of accepted_at
        assert action["acceptance"] == "native_exact_user_input"
    assert "action" not in supervisor.decide(setup.ledger, setup.observation)


@pytest.mark.parametrize("declaration", [False, True])
def test_start_goal_needs_real_native_declaration_not_literal_goal_or_marker(setup, monkeypatch, declaration):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    setup.ledger.update(stage=2, awaiting_goal=True)
    action = {"kind": "start_goal", "stage": 2, "state": "uncertain", "marker": "MECH-WORKFLOW-next",
              "reserved_epoch_ms": 1, "native_session_id": setup.target["native_session_id"],
              "message": "/goal the whole next objective [MECH-WORKFLOW-next]", "native_step_index": 12}
    setup.ledger["actions"]["next"] = action
    record_native_input(setup, action, index=40, declaration=declaration)
    setup.observation["native"]["current_goal"]["goal_text"] = action["message"]
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    assert setup.ledger["awaiting_goal"] is not declaration
    assert action["state"] == ("accepted" if declaration else "uncertain")


def test_legacy_accepted_goal_keeps_original_acceptance_when_exact_proof_arrives(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("must not type"))
    setup.ledger.update(stage=2, awaiting_goal=True)
    action = {"kind": "start_goal", "stage": 2, "state": "accepted", "marker": "MECH-WORKFLOW-next",
              "reserved_epoch_ms": 1, "native_session_id": setup.target["native_session_id"],
              "message": "/goal next objective [MECH-WORKFLOW-next]", "native_step_index": 12,
              "accepted_at": "1970-01-01T00:00:00.001+00:00", "acceptance": "native_workspace_history_marker"}
    setup.ledger["actions"]["next"] = action
    record_native_input(setup, action, index=40, declaration=True)
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    assert not setup.ledger["awaiting_goal"]
    assert action["accepted_at"] == "1970-01-01T00:00:00.001+00:00"
    assert action["acceptance"] == "native_workspace_history_marker"
    assert action["delivery_proof"]["native_step_index"] == 40
    assert action["delivery_verified_at"] != action["accepted_at"]
    assert action["accepted_goal_identity"] == setup.observation["goal_identity"]


def test_dispatch_sends_short_exact_reference_preserving_full_instruction(setup, monkeypatch):
    from kg_microbe_workflows.instructions import MAX_WIRE_BYTES
    sent = []
    instance = make_instance(setup, monkeypatch, lambda source, value: sent.append(value["message"]) or "sent")
    decision = supervisor.decide(setup.ledger, setup.observation)
    full = supervisor.message_for(setup.target, setup.ledger, decision, setup.runtime / "traitmech")
    assert len(full.encode()) > MAX_WIRE_BYTES
    action = instance.dispatch(setup.target, setup.ledger, decision)
    assert action["state"] == "uncertain"
    assert sent == [action["message"]] and len(sent[0].encode()) <= MAX_WIRE_BYTES
    assert sent[0] != full
    artifact = json.loads(Path(action["instruction_artifact"]["path"]).read_text())
    assert artifact["instruction"] == full
    assert artifact["reservation_goal_identity"] == GOAL
    assert "goal_identity" not in artifact
    assert action["goal_identity"] == GOAL
    assert artifact["instruction_sha256"] == action["instruction_sha256"]
    assert supervisor.native_delivery_proof(action, setup.target, setup.observation) is None
    record_native_input(setup, action)
    assert supervisor.native_delivery_proof(action, setup.target, setup.observation)
    # A received short reference does not claim consumption of the artifact.
    assert "artifact_consumed" not in action


@pytest.mark.parametrize("fault", ["control", "oversize", "collision"])
def test_instruction_preflight_failure_spends_no_action_or_repair_budget(setup, monkeypatch, fault):
    from kg_microbe_workflows import instructions
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("no input on preparation refusal"))
    if fault == "control":
        monkeypatch.setattr(supervisor, "message_for", lambda *_: "bad\x1binput")
    elif fault == "oversize":
        monkeypatch.setattr(instructions, "MAX_WIRE_BYTES", 5)
    else:
        decision = supervisor.decide(setup.ledger, setup.observation)
        path = setup.runtime / "traitmech/instructions" / (decision["action_id"] + ".json")
        path.parent.mkdir(parents=True)
        path.write_text("preexisting different content")
    before = copy.deepcopy(setup.ledger["actions"])
    result = instance.dispatch(setup.target, setup.ledger, supervisor.decide(setup.ledger, setup.observation))
    assert result["state"] == "not-sent" and "instruction preparation refused" in result["reason"]
    assert setup.ledger["actions"] == before


@pytest.mark.parametrize("change", ["changed", "missing"])
def test_instruction_change_after_reservation_is_definitely_not_sent(setup, monkeypatch, change):
    instance = make_instance(setup, monkeypatch, lambda *_: pytest.fail("no input for changed artifact"))
    original = instance.save
    changed = False
    def save(target, ledger):
        nonlocal changed
        original(target, ledger)
        if not changed and ledger["actions"]:
            action = next(iter(ledger["actions"].values()))
            if action.get("state") == "reserved":
                path = Path(action["instruction_artifact"]["path"])
                if change == "changed":
                    path.write_text("tampered")
                else:
                    path.unlink()
                changed = True
    monkeypatch.setattr(instance, "save", save)
    action = instance.dispatch(setup.target, setup.ledger, supervisor.decide(setup.ledger, setup.observation))
    assert action["state"] == "not-sent" and action["outcome"] == "instruction-artifact-rejected"
    assert supervisor.repair_decision(setup.ledger, setup.observation, "pending")["phase"] == "closure_blocked"


def test_reference_goal_requires_real_native_declaration_not_literal_or_mixed_input(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: "sent")
    setup.ledger.update(awaiting_goal=True, stage=2)
    action = instance.dispatch(setup.target, setup.ledger, supervisor.decide(setup.ledger, setup.observation))
    assert action["kind"] == "start_goal" and action["message"].startswith("/goal [MECH-WORKFLOW-")
    entry = record_native_input(setup, action, declaration=False)
    assert supervisor.native_delivery_proof(action, setup.target, setup.observation) is None
    entry["native_goal_declaration"] = True
    assert supervisor.native_delivery_proof(action, setup.target, setup.observation)
    entry["supported_input_shape"] = False
    assert supervisor.native_delivery_proof(action, setup.target, setup.observation) is None
    entry["supported_input_shape"] = True
    full = json.loads(Path(action["instruction_artifact"]["path"]).read_text())["instruction"]
    for bad in [action["message"][:-9], "<file>existing.yaml:4: " + action["message"] * 2, full]:
        entry.update(text_sha256=hashlib.sha256(bad.encode()).hexdigest(), text_length=len(bad))
        assert supervisor.native_delivery_proof(action, setup.target, setup.observation) is None


def test_reference_artifact_predecessor_remains_distinct_from_adopted_receipt_identity(setup, monkeypatch):
    instance = make_instance(setup, monkeypatch, lambda *_: "sent")
    setup.ledger.update(awaiting_goal=True, stage=2)
    action = instance.dispatch(setup.target, setup.ledger, supervisor.decide(setup.ledger, setup.observation))
    artifact = json.loads(Path(action["instruction_artifact"]["path"]).read_text())
    assert artifact["reservation_goal_identity"] == GOAL
    assert "goal_identity" not in artifact
    assert action["goal_identity"] == GOAL
    record_native_input(setup, action)
    instance.reconcile(setup.target, setup.ledger, setup.observation)
    receipt = supervisor.receipt_template(setup.ledger, setup.target)
    assert action["state"] == "accepted"
    assert receipt["goal_identity"] == setup.observation["goal_identity"]
    assert receipt["goal_identity"] != artifact["reservation_goal_identity"]
    assert action["goal_identity"] == artifact["reservation_goal_identity"] == GOAL
