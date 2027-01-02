"""Independent native-consumer admissions preserve every prior authority boundary."""
from __future__ import annotations

import json
import shutil
from copy import deepcopy
from functools import cache
from pathlib import Path

import pytest
import yaml
from test_governance_cycle_release_audit import (
    FLEET_PATH,
    MANIFEST,
    PIN,
    RELEASE_PATH,
    commit,
    evolve_payload,
    git,
    init,
    isolated_history,
    put,
)
from test_governance_infrastructure_admission import admitted

from kg_microbe_governance import GovernanceError, scaleup_transition
from kg_microbe_governance.artifacts.scripts.check_vendored_sync import (
    expand_target,
    parse_manifest,
)
from kg_microbe_governance.consumer_admission import SPECS, bootstrap_pending, compose, source_refs
from kg_microbe_governance.cycle_release_audit import audit_release
from kg_microbe_governance.infrastructure_admission import (
    ADMISSION_PATH,
    HISTORICAL_MANIFEST_PATH,
    NATIVE_TESTS,
    canonical_sha,
    sha,
    validate_packaged_transition,
)

SPEC = next(spec for spec in SPECS if spec.consumer.key == "assaymech")
KEY = SPEC.consumer.key


def native_admitted(tmp_path, *, installed=False, bad_ref=False):
    claw, roots, edge_policy, baseline, candidate, edge_anchor = admitted(tmp_path, installed=True)
    edge_bytes = (claw / ADMISSION_PATH).read_bytes()
    native = tmp_path / KEY
    init(native, SPEC.consumer.github)
    put(native, "README.md", "Uninstalled native bootstrap\n")
    bootstrap = commit(native, "empty native bootstrap")
    roots[KEY] = native
    manifest = json.loads((claw / MANIFEST).read_bytes())
    manifest["consumers"][KEY] = {"github": SPEC.consumer.github, "package_path": SPEC.consumer.package_path}
    for artifact in manifest["artifacts"]:
        if artifact["id"] in NATIVE_TESTS:
            artifact["consumers"].append(KEY)
    put(claw, MANIFEST, json.dumps(manifest))
    fleet = yaml.safe_load((claw / FLEET_PATH).read_bytes())
    entry = {**manifest["consumers"][KEY], "display_name": "AssayMech",
             "environment_variable": "ASSAYMECH_ROOT", "schema_paths": ["schema.yaml"],
             "record_globs": ["data/*.yaml"], "vendored_role": "consumer",
             "serialization": {"verified": False, "reason": "No deployed native corpus"},
             "capabilities": {"vendored_sync": {"status": "enabled"}}}
    fleet["mechs"][KEY] = entry
    put(claw, FLEET_PATH, yaml.safe_dump(fleet))
    source = commit(claw, "native admission source snapshot")
    raw = (claw / MANIFEST).read_bytes()
    historical = parse_manifest((claw / HISTORICAL_MANIFEST_PATH).read_bytes())
    policy = {
        "version": 1, "admission_id": SPEC.admission_id, "authority": "infrastructure_only",
        "consumer": {"key": KEY, "github": SPEC.consumer.github, "package_path": SPEC.consumer.package_path},
        "source_ref": (edge_anchor if bad_ref == "wrong_content" else "a" * 40) if bad_ref else source,
        "source_manifest_sha256": sha(raw), "bootstrap_main_ref": bootstrap,
        "fleet_entry_sha256": canonical_sha(entry),
        "historical_declaration_sha256": sha((claw / RELEASE_PATH).read_bytes()),
        "historical_manifest_sha256": sha((claw / HISTORICAL_MANIFEST_PATH).read_bytes()),
        "edge_declaration_sha256": sha(edge_bytes),
        "required_artifacts": sorted(a.artifact_id for a in historical.artifacts if not a.consumers),
    }
    put(claw, SPEC.snapshot, raw.decode())
    put(claw, SPEC.declaration, json.dumps(policy))
    anchor = commit(claw, "explicit protected native admission")
    if installed:
        for artifact in manifest["artifacts"]:
            if artifact["consumers"] == "all" or KEY in artifact["consumers"]:
                target = artifact["target"].replace("{package_path}", SPEC.consumer.package_path)
                put(native, target, (claw / artifact["source"]).read_text())
                (native / target).chmod(int(artifact["mode"], 8))
        put(native, PIN, source + "\n")
        commit(native, "install admitted native snapshot")
    assert (claw / ADMISSION_PATH).read_bytes() == edge_bytes
    return claw, roots, policy, edge_policy, baseline, candidate, edge_anchor, anchor


def composition(root):
    return compose(lambda p: (root / p).read_bytes(), (root / FLEET_PATH).read_bytes(),
                   (root / MANIFEST).read_bytes())


@pytest.fixture(scope="module")
def native_history(tmp_path_factory):
    return native_admitted(tmp_path_factory.mktemp("native-history"))


@pytest.fixture
def native_case(native_history, tmp_path):
    return isolated_history(native_history, tmp_path)


@pytest.mark.parametrize("installed", [False, True])
def test_additional_admission_has_separate_protected_pin_and_no_prior_permissions(tmp_path, installed):
    claw, roots, policy, edge, baseline, candidate, _, anchor = native_admitted(tmp_path, installed=installed)
    assert validate_packaged_transition(claw) == edge
    assert source_refs(claw) == (edge["source_ref"], policy["source_ref"])
    result = audit_release(claw, roots)
    assert result["ok"]
    rows = {r["key"]: r for r in result["repositories"]}
    assert rows[KEY]["allowed_refs"] == [policy["source_ref"]]
    assert rows[KEY]["installation_verified"] is installed
    assert rows[KEY]["checked_artifacts"] == (len(policy["required_artifacts"]) if installed else 0)
    assert rows["edgemech"]["allowed_refs"] == [edge["source_ref"]]
    assert rows["traitmech"]["allowed_refs"] == [baseline]
    assert rows["dufmech"]["allowed_refs"] == [baseline, candidate]
    assert result["consumer_admissions"][0]["anchor"] == anchor


@pytest.mark.parametrize("field", ["unknown_member", "edge_identity", "edge_capability", "native_test", "old_scope"])
def test_composition_cannot_filter_away_unapproved_changes(native_case, field):
    claw, *_ = native_case
    fleet = yaml.safe_load((claw / FLEET_PATH).read_bytes())
    manifest = json.loads((claw / MANIFEST).read_bytes())
    if field == "unknown_member":
        fleet["mechs"]["unknownmech"] = deepcopy(fleet["mechs"][KEY])
        fleet["mechs"]["unknownmech"].update(github="CultureBotAI/UnknownMech", environment_variable="UNKNOWNMECH_ROOT")
    elif field == "edge_identity":
        fleet["mechs"]["edgemech"]["github"] = "CultureBotAI/OtherEdgeMech"
    elif field == "edge_capability":
        fleet["mechs"]["edgemech"]["capabilities"]["vendored_sync"] = {"status": "disabled", "reason": "Mutation"}
    elif field == "native_test":
        next(a for a in manifest["artifacts"] if a["id"] in NATIVE_TESTS)["consumers"].remove(KEY)
    else:
        manifest["artifacts"][0]["consumers"] = [KEY]
    put(claw, FLEET_PATH, yaml.safe_dump(fleet))
    put(claw, MANIFEST, json.dumps(manifest))
    with pytest.raises(GovernanceError):
        composition(claw)


@pytest.mark.parametrize("bad_ref", [True, "wrong_content"])
def test_source_objects_are_required_even_for_first_pending_bootstrap(tmp_path, bad_ref):
    claw, roots, *_ = native_admitted(tmp_path, bad_ref=bad_ref)
    with pytest.raises(GovernanceError):
        audit_release(claw, roots)


@pytest.mark.parametrize("mutation", ["changed_empty_tip", "partial_committed", "uncommitted_artifact"])
def test_bootstrap_is_exact_tip_and_never_partial_installation(native_case, mutation):
    claw, roots, *_ = native_case
    _, _, additions = composition(claw)
    native = roots[KEY]
    if mutation == "changed_empty_tip":
        put(native, "README.md", "changed empty tip\n")
        commit(native)
        assert not bootstrap_pending(native, additions[KEY])
        assert not audit_release(claw, roots)["ok"]
    else:
        put(native, PIN, additions[KEY].policy["source_ref"] + "\n")
        if mutation == "partial_committed":
            commit(native)
            assert not audit_release(claw, roots)["ok"]
        else:
            with pytest.raises(GovernanceError):
                bootstrap_pending(native, additions[KEY])


@pytest.mark.parametrize("mutation", ["edit", "delete", "resurrect", "off_protected"])
def test_declaration_requires_immutable_protected_introduction(native_case, mutation):
    claw, roots, policy, *_ = native_case
    content = (claw / SPEC.declaration).read_bytes()
    if mutation == "edit":
        policy["bootstrap_main_ref"] = "e" * 40
        put(claw, SPEC.declaration, json.dumps(policy))
        commit(claw)
    elif mutation in {"delete", "resurrect"}:
        (claw / SPEC.declaration).unlink()
        commit(claw)
        if mutation == "resurrect":
            put(claw, SPEC.declaration, content.decode())
            commit(claw)
    else:
        current = git(claw, "rev-parse", "HEAD")
        git(claw, "update-ref", "refs/remotes/origin/main", current + "^")
    with pytest.raises(GovernanceError):
        audit_release(claw, roots)
    with pytest.raises(GovernanceError):
        source_refs(claw)


def test_current_payload_cannot_replace_native_pinned_bytes(tmp_path):
    claw, roots, policy, *_ = native_admitted(tmp_path, installed=True)
    _, newer = evolve_payload(claw)
    assert audit_release(claw, roots)["ok"]
    put(roots[KEY], "scripts/legacy.py", newer)
    commit(roots[KEY])
    result = audit_release(claw, roots)
    row = next(r for r in result["repositories"] if r["key"] == KEY)
    assert not result["ok"] and row["allowed_refs"] == [policy["source_ref"]]
    assert any(issue["code"] == "committed_drift" for issue in row["issues"])


def test_pre_admission_protected_base_cannot_activate_candidate_policy(native_case):
    claw, roots, _, edge, _, _, old_head, _ = native_case
    git(claw, "checkout", "--detach", old_head)
    assert source_refs(claw) == (edge["source_ref"],)
    result = audit_release(claw, {k: v for k, v in roots.items() if k != KEY})
    assert result["ok"] and "consumer_admissions" not in result


def test_scaleup_rejects_empty_bootstrap_even_at_declared_head(tmp_path):
    _, _, additions = composition(Path(__file__).parents[1])
    item = additions["scaleupmech"]
    root = tmp_path / "ScaleupMech"
    init(root, item.spec.consumer.github)
    put(root, "README.md", "No installation\n")
    item.policy["bootstrap_main_ref"] = commit(root)
    assert not bootstrap_pending(root, item)
    assert not bootstrap_pending(root, item, committed_only=True)


def test_scaleup_declaration_cannot_select_the_old_private_source():
    root = Path(__file__).parents[1]
    _, _, additions = composition(root)
    item = additions["scaleupmech"]

    def read(path):
        if path == item.spec.declaration:
            return json.dumps(dict(item.policy, source_ref="88e719d5480d0008d6ce082510dcd066775f232b")).encode()
        return (root / path).read_bytes()

    with pytest.raises(GovernanceError, match="reviewed public registration"):
        compose(read, read(FLEET_PATH), read(MANIFEST))


@pytest.mark.parametrize("field,value", [("PUBLIC_SOURCE", None), ("SOURCE_MANIFEST_SHA256", "0" * 64)])
def test_scaleup_composition_requires_the_protected_pair(monkeypatch, field, value):
    monkeypatch.setattr(scaleup_transition, field, value)
    with pytest.raises(GovernanceError, match="reviewed public registration"):
        composition(Path(__file__).parents[1])


def test_real_native_admissions_keep_all_twenty_two_artifacts():
    root = Path(__file__).parents[1]
    _, _, additions = composition(root)
    assert set(additions) == {"cofactormech", "assaymech", "rnatraitsmech", "gapmech", "scaleupmech"}
    expected_refs = {
        "cofactormech": "5790569efd881bd8bca82a04ea278cc462c0c2c8",
        "assaymech": "89bfcebaee8a0fcf99055b2acd1709abb64f8666",
        "rnatraitsmech": "60734fd06a2e83d7d362b580685ebc9031e1615b",
        "gapmech": "13e804579c96308047a1c2665bcc016b4b56596b",
        "scaleupmech": "80c13d234d7cd0a71878da93797129f46c46121c",
    }
    for key, ref in expected_refs.items():
        item = additions[key]
        assert item.policy["source_ref"] == ref
        assert len(item.policy["required_artifacts"]) == 22
        assert NATIVE_TESTS <= set(item.policy["required_artifacts"])


def test_selector_cannot_read_skip_worktree_policy_instead_of_committed_bytes(native_case):
    claw, _, policy, edge, *_ = native_case
    git(claw, "update-index", "--skip-worktree", SPEC.declaration)
    changed = dict(policy)
    changed["source_ref"] = "f" * 40
    put(claw, SPEC.declaration, json.dumps(changed))
    assert git(claw, "status", "--porcelain") == ""
    assert source_refs(claw) == (edge["source_ref"], policy["source_ref"])


@pytest.mark.parametrize("change", ["native_omission", "target", "mode", "source"])
def test_resealing_candidate_source_cannot_change_required_native_contract(native_case, change):
    claw, _, policy, *_ = native_case
    source = json.loads((claw / SPEC.snapshot).read_bytes())
    artifact = next(a for a in source["artifacts"] if a["id"] in NATIVE_TESTS)
    if change == "native_omission":
        policy["required_artifacts"].remove(artifact["id"])
        artifact["consumers"].remove(KEY)
    else:
        artifact[change] = {"target": "scripts/wrong.py", "mode": "0755",
                            "source": "src/kg_microbe_governance/artifacts/wrong.py"}[change]
    raw = json.dumps(source).encode()
    policy["source_manifest_sha256"] = sha(raw)
    put(claw, SPEC.snapshot, raw.decode())
    put(claw, MANIFEST, raw.decode())
    put(claw, SPEC.declaration, json.dumps(policy))
    with pytest.raises(GovernanceError):
        composition(claw)


@pytest.fixture(scope="module")
def fleet_template():
    return yaml.safe_load((Path(__file__).parents[1] / FLEET_PATH).read_bytes())


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.consumer.key)
@pytest.mark.parametrize(
    "mutation",
    [
        {"status": "enabled", "settings": {"slots": ["taxa[].id"]}},
        {"status": "disabled", "reason": "No records yet.", "settings": {"slots": ["taxa[].id"]}},
        {"status": "disabled", "reason": "No records yet.", "reason_claims": {"absent": ["data/records"]}},
    ],
)
def test_post_cutoff_capability_cannot_enable_or_carry_settings_or_claims(spec, mutation, fleet_template):
    root = Path(__file__).parents[1]
    fleet = deepcopy(fleet_template)
    fleet["mechs"][spec.consumer.key]["capabilities"]["taxon_links"] = mutation
    with pytest.raises(GovernanceError, match="cannot enable execution"):
        compose(
            lambda path: (root / path).read_bytes(),
            yaml.safe_dump(fleet).encode(),
            (root / MANIFEST).read_bytes(),
        )


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.consumer.key)
def test_resealed_fleet_entry_cannot_enable_scientific_capability(spec, fleet_template):
    root = Path(__file__).parents[1]
    fleet = deepcopy(fleet_template)
    policy = json.loads((root / spec.declaration).read_bytes())
    fleet["mechs"][spec.consumer.key]["capabilities"]["record_review"] = {"status": "enabled"}
    policy["fleet_entry_sha256"] = canonical_sha(fleet["mechs"][spec.consumer.key])

    def read(path):
        return json.dumps(policy).encode() if path == spec.declaration else (root / path).read_bytes()

    with pytest.raises(GovernanceError, match="cannot enable execution"):
        compose(read, yaml.safe_dump(fleet).encode(), (root / MANIFEST).read_bytes())


@pytest.fixture(scope="module")
def installed_history(tmp_path_factory):
    claw, roots, policy, *_ = native_admitted(tmp_path_factory.mktemp("installed"), installed=True)
    return claw, roots, policy, audit_release(claw, roots)


@pytest.mark.parametrize('victim', ['traitmech', 'dufmech', 'edgemech'])
def test_fully_matching_new_source_does_not_grant_other_consumers_its_pin(
    tmp_path, victim, installed_history,
):
    claw, original, policy, baseline = installed_history
    assert baseline["ok"]
    roots = dict(original)
    roots[victim] = shutil.copytree(original[victim], tmp_path / victim, symlinks=True)
    source = parse_manifest((claw / SPEC.snapshot).read_bytes())
    target = roots[victim]
    consumer = source.consumers[victim]
    for artifact in source.artifacts_for(consumer):
        relative = expand_target(artifact, consumer)
        put(target, relative, (claw / artifact.source).read_text())
        (target / relative).chmod(artifact.mode)
    put(target, PIN, policy['source_ref'] + '\n')
    commit(target, 'Install valid but unauthorized native-consumer source')
    result = audit_release(claw, roots)
    assert not result['ok']
    row = next(r for r in result['repositories'] if r['key'] == victim)
    assert any(i['code'] == 'unexpected_pin' for i in row['issues'])
    assert all(r['checked_artifacts'] == 0 for r in result['repositories'])


def independent_native_admissions(tmp_path, *, include_other=False):
    """Independent source branches need not include another admitted newcomer."""
    claw, roots, edge, _, _, edge_anchor = admitted(tmp_path, installed=True)
    edge_manifest = json.loads((claw / MANIFEST).read_bytes())
    edge_fleet = yaml.safe_load((claw / FLEET_PATH).read_bytes())
    bootstrap = {}
    entries = {}
    snapshots = {}
    refs = {}
    for spec in SPECS:
        consumer = spec.consumer
        target = tmp_path / consumer.key
        init(target, consumer.github)
        put(target, "README.md", consumer.key + " initial bootstrap\n")
        bootstrap[consumer.key] = commit(target)
        roots[consumer.key] = target
        entries[consumer.key] = {
            "github": consumer.github, "package_path": consumer.package_path,
            "display_name": consumer.key, "environment_variable": consumer.key.upper() + "_ROOT",
            "schema_paths": ["schema.yaml"], "record_globs": ["data/*.yaml"],
            "vendored_role": "consumer", "serialization": {"verified": False, "reason": "No deployed corpus"},
            "capabilities": {"vendored_sync": {"status": "enabled"}},
        }
    for spec in SPECS:
        git(claw, "checkout", "-b", "independent-" + spec.consumer.key, edge_anchor)
        source = deepcopy(edge_manifest)
        fleet = deepcopy(edge_fleet)
        members = SPECS if include_other else (spec,)
        for member in members:
            key = member.consumer.key
            source["consumers"][key] = {"github": member.consumer.github, "package_path": member.consumer.package_path}
            fleet["mechs"][key] = entries[key]
            for artifact in source["artifacts"]:
                if artifact["id"] in NATIVE_TESTS:
                    artifact["consumers"].append(key)
        raw = json.dumps(source).encode()
        put(claw, MANIFEST, raw.decode())
        put(claw, FLEET_PATH, yaml.safe_dump(fleet))
        put(claw, "source-identity.txt", spec.consumer.key + "\n")
        refs[spec.consumer.key] = commit(claw, "independent " + spec.consumer.key + " data source")
        snapshots[spec.consumer.key] = raw
    git(claw, "checkout", "main")
    assert git(claw, "rev-parse", "HEAD") == edge_anchor
    current = deepcopy(edge_manifest)
    fleet = deepcopy(edge_fleet)
    historical = parse_manifest((claw / HISTORICAL_MANIFEST_PATH).read_bytes())
    for spec in SPECS:
        key = spec.consumer.key
        current["consumers"][key] = {"github": spec.consumer.github, "package_path": spec.consumer.package_path}
        fleet["mechs"][key] = entries[key]
        for artifact in current["artifacts"]:
            if artifact["id"] in NATIVE_TESTS:
                artifact["consumers"].append(key)
        policy = {
            "version": 1, "admission_id": spec.admission_id, "authority": "infrastructure_only",
            "consumer": {"key": key, "github": spec.consumer.github, "package_path": spec.consumer.package_path},
            "source_ref": refs[key], "source_manifest_sha256": sha(snapshots[key]),
            "bootstrap_main_ref": bootstrap[key], "fleet_entry_sha256": canonical_sha(entries[key]),
            "historical_declaration_sha256": sha((claw / RELEASE_PATH).read_bytes()),
            "historical_manifest_sha256": sha((claw / HISTORICAL_MANIFEST_PATH).read_bytes()),
            "edge_declaration_sha256": sha((claw / ADMISSION_PATH).read_bytes()),
            "required_artifacts": sorted(a.artifact_id for a in historical.artifacts if not a.consumers),
        }
        put(claw, spec.snapshot, snapshots[key].decode())
        put(claw, spec.declaration, json.dumps(policy))
        source = parse_manifest(snapshots[key])
        for artifact in source.artifacts_for(spec.consumer):
            target = expand_target(artifact, spec.consumer)
            put(roots[key], target, (claw / artifact.source).read_text())
            (roots[key] / target).chmod(artifact.mode)
        put(roots[key], PIN, refs[key] + "\n")
        commit(roots[key], "install separately bound source")
    put(claw, MANIFEST, json.dumps(current))
    put(claw, FLEET_PATH, yaml.safe_dump(fleet))
    commit(claw, "protected separate declarations with complete composition")
    return claw, roots, refs, snapshots, edge


def pin_offline_source(monkeypatch, refs, snapshots):
    # Pin the offline authority to the synthetic source with the same exact
    # checks as the real registration. No production revision exists here.
    monkeypatch.setattr(scaleup_transition, "PUBLIC_SOURCE", refs["scaleupmech"])
    monkeypatch.setattr(scaleup_transition, "SOURCE_MANIFEST_SHA256", sha(snapshots["scaleupmech"]))


@pytest.fixture(scope="module")
def independent_histories(tmp_path_factory):
    # One verified starting history per layout. The synthetic authority is
    # scoped to the audit and each test reinstalls it for its own mutation.
    @cache
    def history(include_other):
        claw, roots, refs, snapshots, edge = independent_native_admissions(
            tmp_path_factory.mktemp("independent"), include_other=include_other
        )
        with pytest.MonkeyPatch.context() as patch:
            pin_offline_source(patch, refs, snapshots)
            result = audit_release(claw, roots)
        return claw, roots, refs, snapshots, edge, result

    return history


def test_independent_native_snapshots_compose_without_each_other(independent_histories, monkeypatch):
    claw, roots, refs, snapshots, edge, result = independent_histories(False)
    pin_offline_source(monkeypatch, refs, snapshots)
    for key, raw in snapshots.items():
        assert set(parse_manifest(raw).consumers) & set(refs) == {key}
    assert set(source_refs(claw)) == {edge["source_ref"], *refs.values()}
    assert result["ok"]
    rows = {row["key"]: row for row in result["repositories"]}
    for key, ref in refs.items():
        assert rows[key]["allowed_refs"] == [ref]
        assert rows[key]["installation_verified"]


@pytest.mark.parametrize("victim", ["cofactormech", "assaymech", "rnatraitsmech", "gapmech", "scaleupmech"])
@pytest.mark.parametrize("include_other", [False, True])
def test_new_consumers_cannot_exchange_independently_bound_pins(
    tmp_path, monkeypatch, victim, include_other, independent_histories,
):
    claw, original, refs, snapshots, _, baseline = independent_histories(include_other)
    assert baseline["ok"]
    pin_offline_source(monkeypatch, refs, snapshots)
    roots = dict(original)
    roots[victim] = shutil.copytree(original[victim], tmp_path / victim, symlinks=True)
    other = next(key for key in refs if key != victim)
    put(roots[victim], PIN, refs[other] + "\n")
    commit(roots[victim], "install another newcomer's valid source pin")
    result = audit_release(claw, roots)
    assert not result["ok"]
    row = next(row for row in result["repositories"] if row["key"] == victim)
    assert any(issue["code"] == "unexpected_pin" for issue in row["issues"])
    assert all(row["checked_artifacts"] == 0 for row in result["repositories"])
