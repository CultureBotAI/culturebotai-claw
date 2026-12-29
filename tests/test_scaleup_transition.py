"""#1254. Run the proposed public and retained private paths without live credentials."""

import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from test_public_fleet_materialization import fixture_git
from test_public_repository_metadata import Opener

from kg_microbe_governance import GovernanceError, fleet_audit, private_audit_coverage
from kg_microbe_governance import automatic_fleet_component as component
from kg_microbe_governance import automatic_private_audit as auto
from kg_microbe_governance import private_scaleup_audit as manual
from kg_microbe_governance import scaleup_transition as transition
from kg_microbe_governance.infrastructure_admission import NATIVE_TESTS
from kg_microbe_governance.public_repository_metadata import PublicRepositoryMetadata

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "src/kg_microbe_governance/releases/rnatraitsmech-infrastructure-source-manifest.json"
KEY = transition.KEY
PIN = "b" * 40
HEAD = "c" * 40


@pytest.fixture
def proposed():
    data = json.loads(SNAPSHOT.read_bytes())
    data["consumers"][KEY] = {"github": manual.PRIVATE, "package_path": "src/scaleupmech"}
    for row in data["artifacts"]:
        if row["id"] in NATIVE_TESTS:
            row["consumers"].append(KEY)
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


@pytest.fixture
def active(monkeypatch, proposed):
    monkeypatch.setattr(transition, "PUBLIC_SOURCE", PIN)
    model = manual.parse_manifest(proposed)
    assert transition.is_public(model)
    return model


def test_installed_source_matches_reviewed_registration(proposed):
    assert transition.PUBLIC_SOURCE == "80c13d234d7cd0a71878da93797129f46c46121c"
    assert manual.digest(proposed) == transition.SOURCE_MANIFEST_SHA256
    assert transition.is_public(manual.parse_manifest(proposed))


def test_no_candidate_can_activate_the_public_route(proposed, monkeypatch):
    monkeypatch.setattr(transition, "PUBLIC_SOURCE", None)
    model = manual.parse_manifest(proposed)
    monkeypatch.setenv("PUBLIC_SOURCE", PIN)
    assert transition.PUBLIC_SOURCE is None
    assert not transition.is_public(model)
    assert transition.private_keys(model) == {KEY}
    with pytest.raises(GovernanceError):
        private_audit_coverage.obligation(model)
    with pytest.raises(manual.AuditError):
        PublicRepositoryMetadata([manual.PRIVATE], reviewed_manifest=model)
    monkeypatch.setattr(transition, "PUBLIC_SOURCE", manual.load_policy()["source_ref"])
    assert not transition.is_public(model)


def test_public_source_verification_and_legacy_separation(active, proposed, monkeypatch):
    original = SNAPSHOT.read_bytes()
    binding = dict(checkout_sha=HEAD, protected_main_sha="a" * 40)
    published = {PIN: proposed, HEAD: proposed, "a" * 40: original}
    monkeypatch.setattr(auto, "public_blob", lambda public, path, ref: published[ref])
    policy = manual.load_policy()
    assert auto.private_obligation(None, binding, policy)["required"] is False
    assert private_audit_coverage.obligation(active) is None
    published[PIN] = proposed + b"\n"
    with pytest.raises(manual.AuditError):
        auto.private_obligation(None, binding, policy)
    published[PIN] = original
    with pytest.raises(manual.AuditError):
        auto.private_obligation(None, binding, policy)
    historical = json.loads(proposed)
    historical["artifacts"] = [dict(a, consumers="all") for a in policy["artifacts"]]
    historical["consumers"] = {KEY: historical["consumers"][KEY]}
    old = manual.parse_manifest(auto.canonical(historical))
    assert not transition.is_public(old)
    assert private_audit_coverage.obligation(old).source_ref == policy["source_ref"]
    with pytest.raises(manual.AuditError):
        transition.public_lane(dict(protected=old, candidate=active))


@pytest.mark.parametrize("field", ["artifact_id", "source", "target", "mode", "sha256"])
def test_any_changed_file_refuses_public_routing(active, field):
    first = active.artifacts[0]
    changed = replace(first, **{field: 0o600 if field == "mode" else "other"})
    model = replace(active, artifacts=(changed, *active.artifacts[1:]))
    assert not transition.is_public(model)
    assert not transition.is_public(replace(active, pin_path="other"))
    with pytest.raises(manual.AuditError):
        transition.is_public(replace(active, consumers={"alias": active.consumers[KEY]}))


@pytest.mark.parametrize("field,value", [("id", 1), ("private", True), ("visibility", "private"),
                                         ("default_branch", "other"), ("full_name", "other")])
def test_metadata_rechecks_public_identity(active, field, value):
    client = PublicRepositoryMetadata([manual.PRIVATE], reviewed_manifest=active)
    metadata = dict(full_name=manual.PRIVATE, private=False, visibility="public",
                    default_branch="main", id=manual.PRIVATE_ID)
    client._opener = Opener(auto.canonical(metadata))
    assert client.get(manual.PRIVATE) == metadata
    client._opener = Opener(auto.canonical({**metadata, field: value}))
    with pytest.raises(manual.AuditError):
        client.get(manual.PRIVATE)


@pytest.fixture
def installation(active, monkeypatch):
    rows = active.artifacts_for(active.consumers[KEY])
    assert len(rows) == 22
    blobs = {active.pin_path: ("100644", (PIN + "\n").encode())}
    for a in rows:
        path = a.target.replace("{package_path}", "src/scaleupmech")
        blobs[path] = (f"100{a.mode:03o}", a.artifact_id.encode())
    # Use synthetic payloads to isolate this test from future canonical edits.
    adapted = replace(active, artifacts=tuple(
        replace(a, sha256=manual.digest(a.artifact_id.encode()))
        if a.applies_to(KEY) else a for a in active.artifacts))
    monkeypatch.setattr(transition, "PROFILE", transition.profile(adapted))
    return adapted, blobs


def test_exact_committed_installation_and_failed_mutations(installation, monkeypatch):
    adapted, blobs = installation
    monkeypatch.setattr(fleet_audit, "_head_blob", lambda root, head, path: blobs.get(path))
    transition.verify_installation(ROOT, HEAD, adapted)
    for path, valid in list(blobs.items()):
        for invalid in [None, ("120000", valid[1]), (valid[0], b"wrong")]:
            blobs[path] = invalid
            with pytest.raises(manual.AuditError):
                transition.verify_installation(ROOT, HEAD, adapted)
        blobs[path] = valid


def test_public_clone_checks_the_installed_tree(installation, monkeypatch, tmp_path):
    model, blobs = installation
    model = replace(model, consumers={KEY: model.consumers[KEY]})
    source = tmp_path / "source"
    source.mkdir()
    fixture_git(source, "init", "--template=", "--initial-branch=main")
    for path, (mode, content) in blobs.items():
        target = source / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(int(mode[-3:], 8))
    (source / "unrequested.txt").write_text("unrelated content")

    def commit():
        fixture_git(source, "add", ".")
        fixture_git(source, "-c", "user.name=Offline fixture", "-c",
                    "user.email=fixture@example.invalid", "commit", "-m", "test install")

    original = component.git

    def offline(root, *args):
        if args[0] == "clone":
            assert args[-2] == "https://github.com/CultureBotAI/ScaleupMech.git"
            args = (*args[:-2], source.as_uri(), args[-1])
        return original(root, *args)

    commit()
    monkeypatch.setattr(component, "git", offline)
    monkeypatch.setattr(PublicRepositoryMetadata, "get", lambda self, repo: {
        "full_name": repo, "private": False, "visibility": "public",
        "id": manual.PRIVATE_ID, "default_branch": "main",
    })
    values = dict(protected=model, candidate=model)
    root = component.clone_public(None, tmp_path / "first", values)[KEY]
    assert all((root / path).read_bytes() == content for path, (_, content) in blobs.items())
    assert not (root / "unrequested.txt").exists()
    (source / model.pin_path).write_bytes(b"wrong")
    commit()
    with pytest.raises(manual.AuditError):
        component.clone_public(None, tmp_path / "wrong", values)


def test_public_report_requires_full_counts_and_authenticated_pin(active):
    model = replace(active, consumers={KEY: active.consumers[KEY]})
    values = dict(protected=model, candidate=model)
    row = dict(key=KEY, github=manual.PRIVATE, head=HEAD, expected_artifacts=22, checked_artifacts=22, issues=[])
    protected = dict(row, pin=PIN, state="audited")
    candidate = dict(row, pin=None, state="tracked")
    report = dict(version=1, kind="public_fleet_component", parent={}, manifest_sha256={},
                  public_component_ok=True, full_fleet_ok=True, private_required=False,
                  lanes=dict(protected=[protected], candidate=[candidate]))

    def check():
        return component.validate_report(auto.canonical(report), values, {}, {}, {"candidate": {KEY: HEAD}})

    assert check() == report
    for valid in (candidate, protected):
        def finish(row):
            return private_audit_coverage.complete_rows(
                model.consumers, [row], {}, model, now=datetime.now(timezone.utc))

        assert finish(valid) == [valid]
        for invalid in [dict(valid, checked_artifacts=21), dict(valid, expected_artifacts=0),
                        dict(valid, state="pending_bootstrap"), dict(valid, pin="e" * 40),
                        dict(valid, head=None)]:
            with pytest.raises(GovernanceError):
                finish(invalid)
    protected["pin"] = "d" * 40
    with pytest.raises(manual.AuditError):
        check()
    protected["pin"] = PIN
    candidate.update(state="pending_bootstrap", checked_artifacts=0)
    with pytest.raises(manual.AuditError):
        check()
    report["lanes"]["candidate"] = []
    with pytest.raises(manual.AuditError):
        check()
