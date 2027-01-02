"""Offline exact-cohort release boundaries for #849; no downstream execution."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from kg_microbe_governance import GovernanceError
from kg_microbe_governance import cycle_release_audit as lane
from kg_microbe_governance.cycle_release_audit import (
    CANARY,
    FLEET_PATH,
    PARENT_PATH,
    RELEASE_ID,
    RELEASE_PATH,
    WORKFLOW_ASSETS,
    audit_release,
    main,
    parse_release,
)

MANIFEST = "src/kg_microbe_governance/vendored_artifacts.json"
PIN = "scripts/.vendored_canon_ref"
SOURCE = "src/kg_microbe_governance/artifacts/"


def git(root, *args):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(root), *args],
        capture_output=True, text=True, check=True,
        env={key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
    ).stdout.strip()


def put(root, path, content):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    return target


def init(root, identity):
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Offline release fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    git(root, "remote", "add", "origin", f"https://github.com/{identity}.git")


def commit(root, message="fixture"):
    git(root, "add", "-A")
    git(root, "commit", "-m", message)
    head = git(root, "rev-parse", "HEAD")
    git(root, "update-ref", "refs/remotes/origin/main", head)
    return head


def descriptor(identifier, source, target, payload, consumers="all"):
    return {"id": identifier, "source": source, "target": target,
            "sha256": hashlib.sha256(payload.encode()).hexdigest(),
            "mode": "0644", "consumers": consumers}


def build(tmp_path, alter=None, alter_policy=None, include_canary=True, native_contracts=False, extra_artifact=False):
    """Two declared fixture Mechs contrast canary and noncanary behavior."""
    claw = tmp_path / "trusted-claw"
    init(claw, "CultureBotAI/culturebotai-claw")
    consumers = {
        CANARY: {"github": "CultureBotAI/DUFMech", "package_path": "src/dufmech"},
        "traitmech": {"github": "CultureBotAI/TraitMech", "package_path": "src/traitmech"},
    }
    if not include_canary:
        consumers.pop(CANARY)
    fleet = {
        "version": 1,
        "capability_catalogue": {"vendored_sync": {}},
        "vendored_governance": {"state": "authoritative", "canonical_repository": "CultureBotAI/culturebotai-claw",
                               "manifest_path": MANIFEST, "pin_path": PIN},
        "mechs": {
            key: {**row, "display_name": key, "environment_variable": key.upper() + "_ROOT",
                  "schema_paths": ["schema.yaml"], "record_globs": ["data/*.yaml"],
                  "vendored_role": "consumer", "capabilities": {
                      "vendored_sync": {"status": "enabled"},
                  }} for key, row in consumers.items()
        },
    }
    legacy = descriptor("legacy", SOURCE + "legacy.py", "scripts/legacy.py", "legacy source\n")
    artifacts = [legacy]
    if native_contracts:
        from kg_microbe_governance.infrastructure_admission import NATIVE_TESTS
        artifacts.extend(descriptor(key, SOURCE + key + ".py", "tests/" + key + ".py", key + "\n")
                         for key in sorted(NATIVE_TESTS))
    baseline_doc = {"version": 1, "canonical_repository": "CultureBotAI/culturebotai-claw",
                    "pin_path": PIN, "consumers": consumers, "artifacts": artifacts}
    if extra_artifact:
        additional = descriptor("additional", SOURCE + "additional.py", "scripts/additional.py", "extra source\n")
        baseline_doc["artifacts"].append(additional)
        put(claw, additional["source"], "extra source\n")
    put(claw, FLEET_PATH, yaml.safe_dump(fleet))
    put(claw, MANIFEST, json.dumps(baseline_doc))
    put(claw, legacy["source"], "legacy source\n")
    for artifact in artifacts[1:]:
        if artifact["id"] != "additional":
            put(claw, artifact["source"], artifact["id"] + "\n")
    baseline = commit(claw, "baseline")
    for path in WORKFLOW_ASSETS:
        put(claw, path, "canonical fixture text\n")
    parent = {"version": "2.0.0", "schema_version": "2.0.0",
              "stages": [{"key": "open_issue_triage"}, *[{"key": f"stage_{n}"} for n in range(2, 8)]]}
    put(claw, PARENT_PATH, yaml.safe_dump(parent))
    if alter is not None:
        alter(claw)
    candidate = commit(claw, "publish immutable cycle release")
    policy = {"version": 1, "release_id": RELEASE_ID, "baseline_ref": baseline,
              "release_ref": candidate, "canary": CANARY, "parent_version": "2.0.0",
              "manifest_sha256": hashlib.sha256((claw / MANIFEST).read_bytes()).hexdigest(),
              "workflow_assets": {path: hashlib.sha256((claw / path).read_bytes()).hexdigest()
                                  for path in WORKFLOW_ASSETS}}
    if alter_policy is not None:
        alter_policy(policy)
    put(claw, RELEASE_PATH, json.dumps(policy))
    commit(claw, "introduce reviewed lane")
    roots = {}
    for key, row in consumers.items():
        root = tmp_path / key
        init(root, row["github"])
        put(root, "scripts/legacy.py", "legacy source\n")
        for artifact in artifacts[1:]:
            put(root, artifact["target"], (claw / artifact["source"]).read_text())
        put(root, PIN, baseline + "\n")
        commit(root)
        roots[key] = root
    return claw, roots, baseline, candidate


def adopt(claw, root, ref):
    document = json.loads(git(claw, "show", f"{ref}:{MANIFEST}"))
    for artifact in document["artifacts"]:
        if artifact["consumers"] == "all" or CANARY in artifact["consumers"]:
            text = subprocess.run(["git", "-C", str(claw), "show", f"{ref}:{artifact['source']}"],
                                  capture_output=True, text=True, check=True).stdout
            target = put(root, artifact["target"], text)
            target.chmod(int(artifact["mode"], 8))
    put(root, PIN, ref + "\n")
    commit(root, "adopt exact release")


def isolated_history(history, tmp_path):
    """Copy only synthetic repositories, including private refs and indexes.

    No hard links or alternates. Tests can edit tracked files, commit, change
    origins and remove objects without changing another case's starting state.
    """
    claw, roots, *metadata = history
    local = shutil.copytree(claw, tmp_path / claw.name, symlinks=True)
    consumers = {
        key: shutil.copytree(repo, tmp_path / repo.name, symlinks=True)
        for key, repo in roots.items()
    }
    return local, consumers, *deepcopy(metadata)


@pytest.fixture(scope="module")
def release_history(tmp_path_factory):
    return build(tmp_path_factory.mktemp("release-history"))


@pytest.fixture
def release_case(release_history, tmp_path):
    return isolated_history(release_history, tmp_path)


@pytest.mark.parametrize("adopted", [False, True])
def test_pending_and_exact_single_canary_adoption_keep_other_mech_at_baseline(release_case, adopted):
    claw, roots, baseline, candidate = release_case
    if adopted:
        adopt(claw, roots[CANARY], candidate)
    result = audit_release(claw, roots)
    assert result["ok"]
    assert result["baseline_ref"] == baseline and result["candidate_ref"] == candidate
    assert result["counts"] == {"pending": int(not adopted), "adopted": int(adopted), "retained": 1, "invalid": 0}
    assert all(row["checked_artifacts"] == row["expected_artifacts"] for row in result["repositories"])
    other = next(row for row in result["repositories"] if row["key"] == "traitmech")
    assert other["pin"] == baseline and other["allowed_refs"] == [baseline]


def test_later_unrelated_trusted_commit_keeps_exact_introducing_candidate(release_case):
    claw, roots, _, candidate = release_case
    put(claw, "unrelated.txt", "next main commit\n")
    newer = commit(claw)
    adopt(claw, roots[CANARY], candidate)
    result = audit_release(claw, roots)
    assert result["ok"] and result["trusted_head"] == newer
    assert result["candidate_ref"] == candidate != newer


def test_older_protected_lane_base_remains_valid(release_case):
    claw, roots, _, candidate = release_case
    lane = git(claw, "rev-parse", "HEAD")
    put(claw, "unrelated.txt", "later main\n")
    newer = commit(claw)
    git(claw, "checkout", "--detach", lane)
    adopt(claw, roots[CANARY], candidate)
    result = audit_release(claw, roots)
    assert result["ok"] and result["trusted_head"] == lane
    assert result["trusted_origin_main"] == newer


def test_release_on_merged_side_parent_is_not_protected_first_parent(release_case):
    claw, roots, baseline, candidate = release_case
    git(claw, "branch", "feature")
    git(claw, "checkout", "-b", "protected", baseline)
    put(claw, "protected.txt", "independent main\n")
    commit(claw)
    git(claw, "merge", "--no-ff", "feature", "-m", "merge feature")
    merged = git(claw, "rev-parse", "HEAD")
    git(claw, "update-ref", "refs/remotes/origin/main", merged)
    adopt(claw, roots[CANARY], candidate)
    with pytest.raises(GovernanceError, match="first-parent history"):
        audit_release(claw, roots)


def evolve_payload(claw, *, update_digest=True):
    """Publish different valid current bytes while release history stays fixed."""
    document = json.loads((claw / MANIFEST).read_text())
    payload = "changed canonical source\n"
    put(claw, document["artifacts"][0]["source"], payload)
    if update_digest:
        document["artifacts"][0]["sha256"] = hashlib.sha256(payload.encode()).hexdigest()
    put(claw, MANIFEST, json.dumps(document))
    return commit(claw, "publish future canonical payload"), payload


@pytest.mark.parametrize("adopted", [False, True])
def test_later_valid_payload_and_digest_keep_exact_historical_cohort(release_case, adopted):
    claw, roots, baseline, candidate = release_case
    if adopted:
        adopt(claw, roots[CANARY], candidate)
    declaration = (claw / RELEASE_PATH).read_bytes()
    newer, payload = evolve_payload(claw)
    assert (claw / RELEASE_PATH).read_bytes() == declaration
    result = audit_release(claw, roots)
    assert result["ok"] and result["trusted_head"] == newer
    assert result["candidate_ref"] == candidate and result["baseline_ref"] == baseline
    assert all((root / "scripts/legacy.py").read_text() != payload for root in roots.values())
    assert result["counts"]["adopted"] == int(adopted)


def test_later_current_payload_still_requires_its_own_checksum(release_case):
    claw, roots, _, _ = release_case
    evolve_payload(claw, update_digest=False)
    with pytest.raises(GovernanceError, match="checksum drift"):
        audit_release(claw, roots)


@pytest.mark.parametrize("key", [CANARY, "traitmech"])
def test_new_current_payload_cannot_replace_pinned_target_bytes(release_case, key):
    claw, roots, _, candidate = release_case
    adopt(claw, roots[CANARY], candidate)
    _, payload = evolve_payload(claw)
    put(roots[key], "scripts/legacy.py", payload)
    commit(roots[key], "wrong new payload under unchanged historical pin")
    result = audit_release(claw, roots)
    assert not result["ok"]
    row = next(row for row in result["repositories"] if row["key"] == key)
    assert any(issue["code"] == "committed_drift" for issue in row["issues"])


@pytest.mark.parametrize("field", [
    "id", "source", "target", "mode", "consumers", "add_artifact", "remove_artifact",
    "github", "package_path", "consumer_key", "pin_path",
])
def test_later_main_cannot_change_any_active_authority_or_layout(tmp_path, field):
    claw, roots, _, _ = build(tmp_path, extra_artifact=True)
    document = json.loads((claw / MANIFEST).read_text())
    fleet = yaml.safe_load((claw / FLEET_PATH).read_text())
    artifact = document["artifacts"][0]
    if field in {"id", "target"}:
        artifact[field] = "different" if field == "id" else "scripts/different.py"
    elif field == "source":
        artifact["source"] = SOURCE + "different.py"
        put(claw, artifact["source"], "legacy source\n")
    elif field == "mode":
        artifact["mode"] = "0755"
        (claw / artifact["source"]).chmod(0o755)
    elif field == "consumers":
        artifact["consumers"] = [CANARY]
    elif field == "add_artifact":
        added = descriptor("new", SOURCE + "new.py", "scripts/new.py", "new source\n")
        document["artifacts"].append(added)
        put(claw, added["source"], "new source\n")
    elif field == "remove_artifact":
        document["artifacts"].pop()
    elif field in {"github", "package_path"}:
        value = "CultureBotAI/OtherMech" if field == "github" else "src/different"
        document["consumers"]["traitmech"][field] = value
        fleet["mechs"]["traitmech"][field] = value
    elif field == "consumer_key":
        document["consumers"]["different"] = document["consumers"].pop("traitmech")
        fleet["mechs"]["different"] = fleet["mechs"].pop("traitmech")
    else:
        document["pin_path"] = "scripts/different-pin"
        fleet["vendored_governance"]["pin_path"] = document["pin_path"]
    put(claw, MANIFEST, json.dumps(document))
    put(claw, FLEET_PATH, yaml.safe_dump(fleet))
    commit(claw)
    with pytest.raises(GovernanceError, match="authority/layout differs"):
        audit_release(claw, roots)


def test_later_workflow_assets_are_not_substitutes_for_pinned_release_assets(release_case):
    claw, roots, _, candidate = release_case
    for path in WORKFLOW_ASSETS:
        put(claw, path, "future workflow source; intentionally not a valid v2 parent\n")
    newer = commit(claw, "publish future workflow assets")
    adopt(claw, roots[CANARY], candidate)
    result = audit_release(claw, roots)
    assert result["ok"] and result["trusted_head"] == newer
    assert result["candidate_ref"] == candidate


@pytest.mark.parametrize("key", [CANARY, "traitmech"])
def test_only_duf_can_advance_and_only_to_the_exact_candidate(release_case, key):
    claw, roots, _, candidate = release_case
    put(claw, "later.txt", "later\n")
    later = commit(claw)
    put(roots[key], PIN, (later if key == CANARY else candidate) + "\n")
    commit(roots[key])
    result = audit_release(claw, roots)
    assert not result["ok"]
    assert any(issue["code"] == "unexpected_pin" for row in result["repositories"] for issue in row["issues"])
    assert all(row["checked_artifacts"] == 0 for row in result["repositories"])


@pytest.mark.parametrize("change", ["modified", "deleted_reintroduced", "mode"])
def test_declaration_history_cannot_silently_reanchor_a_release(release_case, change):
    claw, roots, _, _ = release_case
    path = claw / RELEASE_PATH
    original = path.read_text()
    if change == "modified":
        path.write_text(original + "\n")
    elif change == "mode":
        path.chmod(0o755)
    else:
        path.unlink()
        commit(claw, "delete declaration")
        path.write_text(original)
    commit(claw)
    with pytest.raises(GovernanceError, match="modified|reintroduced|mode"):
        audit_release(claw, roots)


def test_cycle_release_cannot_change_governance_even_with_matching_digest(tmp_path):
    def alter(claw):
        document = json.loads((claw / MANIFEST).read_text())
        document["artifacts"][0]["target"] = "scripts/unreviewed.py"
        put(claw, MANIFEST, json.dumps(document))
    claw, roots, _, _ = build(tmp_path, alter)
    with pytest.raises(GovernanceError, match="preserve exact baseline"):
        audit_release(claw, roots)


@pytest.mark.parametrize("defect", ["version", "first_key", "length"])
def test_release_parent_must_be_v2_seven_goals_even_with_matching_hash(tmp_path, defect):
    def alter(claw):
        parent = yaml.safe_load((claw / PARENT_PATH).read_text())
        if defect == "version":
            parent["version"] = "1.0.0"
        elif defect == "first_key":
            parent["stages"][0]["key"] = "add_records"
        else:
            parent["stages"].pop()
        put(claw, PARENT_PATH, yaml.safe_dump(parent))
    claw, roots, _, _ = build(tmp_path, alter)
    with pytest.raises(GovernanceError, match="seven-goal parent"):
        audit_release(claw, roots)


def test_trusted_artifact_checksum_must_hold(tmp_path):
    def alter(claw):
        put(claw, SOURCE + "legacy.py", "unreviewed bytes\n")
    claw, roots, _, _ = build(tmp_path, alter)
    with pytest.raises(GovernanceError, match="checksum drift"):
        audit_release(claw, roots)


@pytest.mark.parametrize("defect", ["wrong_origin", "dirty", "untrusted_head"])
def test_claw_execution_boundary_requires_clean_canonical_main_history(release_case, defect):
    claw, roots, baseline, _ = release_case
    if defect == "wrong_origin":
        git(claw, "remote", "set-url", "origin", "https://github.com/Other/Authority")
    elif defect == "dirty":
        put(claw, "unreviewed.py", "unreviewed source\n")
    else:
        git(claw, "update-ref", "refs/remotes/origin/main", baseline)
    with pytest.raises(GovernanceError, match="expected|dirty|protected"):
        audit_release(claw, roots)


@pytest.mark.parametrize("defect", ["missing", "wrong_origin", "dirty", "non_main", "duplicate"])
def test_every_consumer_root_must_pass_preflight(release_case, defect):
    claw, roots, _, _ = release_case
    root = roots["traitmech"]
    if defect == "missing":
        roots.pop("traitmech")
    elif defect == "duplicate":
        roots["traitmech"] = roots[CANARY]
    elif defect == "wrong_origin":
        git(root, "remote", "set-url", "origin", "https://github.com/Other/Wrong")
    elif defect == "dirty":
        put(root, "dirty.txt", "untracked\n")
    else:
        previous = git(root, "rev-parse", "HEAD")
        put(root, "ahead.txt", "local commit\n")
        commit(root)
        git(root, "update-ref", "refs/remotes/origin/main", previous)
    if defect in {"missing", "duplicate"}:
        with pytest.raises(GovernanceError, match="every exact fleet root|distinct"):
            audit_release(claw, roots)
    else:
        result = audit_release(claw, roots)
        assert not result["ok"]
        assert all(row["checked_artifacts"] == 0 for row in result["repositories"])


@pytest.mark.parametrize("defect", ["committed_bytes", "committed_mode", "masked_worktree", "unsafe_mode", "symlink"])
def test_committed_blobs_modes_and_safe_working_paths_are_all_required(release_case, defect):
    claw, roots, _, _ = release_case
    root = roots["traitmech"]
    artifact = root / "scripts/legacy.py"
    if defect == "committed_bytes":
        artifact.write_text("changed bytes\n")
        commit(root)
    elif defect == "committed_mode":
        artifact.chmod(0o755)
        commit(root)
    elif defect == "masked_worktree":
        artifact.write_text("wrong committed source\n")
        commit(root)
        git(root, "update-index", "--skip-worktree", "scripts/legacy.py")
        artifact.write_text("legacy source\n")
    elif defect == "unsafe_mode":
        artifact.chmod(0o666)
    else:
        artifact.unlink()
        artifact.symlink_to("../elsewhere")
        put(root, "elsewhere", "legacy source\n")
        commit(root)
    result = audit_release(claw, roots)
    assert not result["ok"]
    issues = [issue for row in result["repositories"] for issue in row["issues"]]
    assert any(issue["code"] in {"committed_drift", "working_artifact"} for issue in issues)


def test_historical_payload_is_checked_without_executing_it(release_case):
    claw, roots, _, candidate = release_case
    # Fixture "new runner" and "legacy source" are invalid Python. Successful
    # audit proves neither trusted historical nor downstream payload is loaded.
    adopt(claw, roots[CANARY], candidate)
    assert audit_release(claw, roots)["ok"]


def test_unknown_policy_fields_and_duplicate_keys_are_refused(release_case):
    claw, _, _, _ = release_case
    policy = json.loads((claw / RELEASE_PATH).read_text())
    with pytest.raises(GovernanceError, match="unknown fields"):
        parse_release(json.dumps({**policy, "allow_other_mechs": True}).encode())
    with pytest.raises(GovernanceError, match="duplicate"):
        parse_release(b'{"version":1,"version":1}')
    policy["workflow_assets"] = {"unapproved/path": "a" * 64}
    with pytest.raises(GovernanceError, match="exactly the parent"):
        parse_release(json.dumps(policy).encode())


def test_packaged_release_binds_exact_manifest_and_workflow_assets():
    from kg_microbe_governance.infrastructure_admission import (
        HISTORICAL_MANIFEST_PATH,
        validate_packaged_transition,
    )
    root = Path(__file__).resolve().parents[1]
    policy = parse_release((root / RELEASE_PATH).read_bytes())
    # The immutable release still binds its original bytes. Current admission
    # is an additional checked policy, not a replacement digest in that release.
    assert policy["manifest_sha256"] == hashlib.sha256((root / HISTORICAL_MANIFEST_PATH).read_bytes()).hexdigest()
    validate_packaged_transition(root)


def test_packaged_release_preserves_approved_immutable_identity():
    root = Path(__file__).resolve().parents[1]
    content = (root / RELEASE_PATH).read_bytes()
    policy = parse_release(content)
    # Immutable declaration introduced on protected main by #924 (a521f5bb).
    # Bind its exact bytes, including all digests, without Git/network access.
    assert hashlib.sha256(content).hexdigest() == "89a362436eb3df0f3b4bfdb9feeaf9a258b2476291e565a744568b41f9445697"
    assert policy["baseline_ref"] == "76c1ebeea3fc7f80bf1abe044688f298f390cfac"
    assert policy["release_ref"] == "c26f3a0906916f9641a5f82b004b5541ae5fbe52"
    assert policy["canary"] == CANARY and policy["parent_version"] == "2.0.0"
    # Digests bind blobs at release_ref, not today's files. Historical audit
    # fixtures below enforce every declared digest without shallow-clone or
    # network dependencies; the real release gate checks protected Git history.
    assert set(policy["workflow_assets"]) == WORKFLOW_ASSETS


@pytest.mark.parametrize("path", sorted(WORKFLOW_ASSETS))
def test_each_declared_release_asset_digest_is_enforced(tmp_path, path):
    def alter_policy(policy):
        policy["workflow_assets"][path] = "0" * 64
    claw, roots, _, _ = build(tmp_path, alter_policy=alter_policy)
    with pytest.raises(GovernanceError, match="workflow asset digest differs"):
        audit_release(claw, roots)


@pytest.mark.parametrize("field,value", [
    ("canary", "traitmech"), ("parent_version", "1.0.0"),
    ("release_ref", "main"), ("baseline_ref", "b" * 7),
    ("manifest_sha256", "A" * 64), ("version", True),
])
def test_policy_cannot_widen_the_canary_or_use_mutable_refs(release_case, field, value):
    claw, _, _, _ = release_case
    policy = json.loads((claw / RELEASE_PATH).read_text())
    policy[field] = value
    with pytest.raises(GovernanceError):
        parse_release(json.dumps(policy).encode())


def test_release_ref_must_be_in_verified_main_history(tmp_path):
    claw, roots, _, _ = build(tmp_path, alter_policy=lambda p: p.update(release_ref="0" * 40))
    with pytest.raises(GovernanceError, match="first-parent history"):
        audit_release(claw, roots)


def test_canary_must_exist_in_the_manifest_cohort(tmp_path):
    claw, roots, _, _ = build(tmp_path, include_canary=False)
    with pytest.raises(GovernanceError, match="not a manifest-defined consumer"):
        audit_release(claw, roots)


def test_audit_detects_a_head_change_during_payload_checks(release_case, monkeypatch):
    claw, roots, _, _ = release_case
    original = lane.check_repository
    changed = False
    def check(root, *args, **kwargs):
        nonlocal changed
        result = original(root, *args, **kwargs)
        if not changed:
            changed = True
            put(roots["traitmech"], "concurrent.txt", "concurrent main commit\n")
            commit(roots["traitmech"])
        return result
    monkeypatch.setattr(lane, "check_repository", check)
    with pytest.raises(GovernanceError, match="changed during the release audit"):
        audit_release(claw, roots)


def test_cli_writes_json_outside_checkouts_and_returns_nonzero_on_failure(tmp_path, release_case, capsys):
    claw, roots, _, _ = release_case
    argv = ["--trusted-root", str(claw)]
    for key, root in roots.items():
        argv.extend(["--target-root", f"{key}={root}"])
    output = tmp_path / "report.json"
    assert main([*argv, "--json-output", str(output)]) == 0
    assert json.loads(output.read_text())["counts"]["pending"] == 1
    assert json.loads(capsys.readouterr().out)["ok"]
    assert main([*argv, "--json-output", str(roots[CANARY] / "forbidden.json")]) == 2
    assert not (roots[CANARY] / "forbidden.json").exists()
    assert not json.loads(capsys.readouterr().out)["ok"]
    put(roots[CANARY], "dirty.txt", "dirty\n")
    assert main(argv) == 1
    assert not json.loads(capsys.readouterr().out)["ok"]
    git(claw, "remote", "set-url", "origin", "https://github.com/Other/Wrong")
    assert main([*argv, "--json-output", str(output)]) == 2
    assert not json.loads(output.read_text())["ok"]
    assert "error" in json.loads(capsys.readouterr().out)
