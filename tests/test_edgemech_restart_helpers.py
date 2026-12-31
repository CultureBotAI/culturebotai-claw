"""Offline coordinator preparation and provenance controls for EdgeMech#228."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "scripts/adhoc/edgemech_restart_20261120"


def load(name):
    spec = importlib.util.spec_from_file_location(name, DIRECTORY / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepare = load("prepare_coordinator")


def test_checkout_trust_remains_manual():
    assert not (DIRECTORY / "answer_exact_trust_once.py").exists()


def test_selected_commit_and_docs_only_delta():
    selected = {"headRefOid": "a" * 40}
    prepare.validate_delta(selected, "a" * 40, ["docs/plan.md"])
    with pytest.raises(ValueError, match="selected commit"):
        prepare.validate_delta(selected, "b" * 40, ["docs/plan.md"])
    with pytest.raises(ValueError, match="documentation-only"):
        prepare.validate_delta(selected, "a" * 40, ["docs/plan.md", "src/runner.py"])


@pytest.mark.parametrize("bad", ["abc", "HEAD", "a" * 39, "g" * 40])
def test_selection_requires_full_commit(tmp_path, bad):
    path = tmp_path / "selection.json"
    path.write_text(json.dumps({"headRefOid": bad, "headRefName": "docs/review"}))
    with pytest.raises(ValueError, match="Full selected"):
        prepare.selection(path)


@pytest.fixture
def bootstrap(tmp_path, monkeypatch):
    selected = tmp_path / "selected.json"
    selected.write_text(json.dumps({"headRefOid": "a" * 40, "headRefName": "docs/review"}))
    prior = tmp_path / "prior.json"
    prior.write_text(json.dumps({"headRefOid": "b" * 40, "headRefName": "code/review"}))
    request = tmp_path / "REQUEST.md"
    request.write_text("Explicit test request")
    receipt, destination = tmp_path / "receipt.json", tmp_path / "coordinator"
    state = {"lease": False}
    repo = SimpleNamespace(is_dirty=lambda **kwargs: False, head=SimpleNamespace(commit=SimpleNamespace(hexsha="c" * 40)))
    target = SimpleNamespace(path=tmp_path / "canonical", expected_repository="CultureBotAI/EdgeMech", open=lambda: repo)
    target.path.mkdir()
    monkeypatch.setattr(prepare.RepositorySettings, "from_environment",
                        lambda **kwargs: SimpleNamespace(get_target=lambda key: target))
    monkeypatch.setattr(prepare, "RepositoryTarget", lambda *args: SimpleNamespace(open=lambda: repo))
    monkeypatch.setattr(prepare, "merged_repository_environment", lambda *args: {"OPENCLAW_WORKSPACE": str(tmp_path / "workspace")})

    @contextmanager
    def lock(name, operation):
        assert name == "edgemech"
        state["lease"] = True
        try:
            yield
        finally:
            state["lease"] = False

    def manager(config):
        assert config == {"locks_dir": str(tmp_path / "workspace" / "locks")}
        return SimpleNamespace(lock=lock)

    monkeypatch.setattr(prepare, "LockManager", manager)

    def run(argv, cwd=None):
        if argv[:2] == ["git", "clone"]:
            assert state["lease"]
            Path(argv[-1]).mkdir()
        if "FETCH_HEAD" in argv:
            return "a" * 40 + "\n"
        if "diff" in argv:
            return "docs/review.md\n"
        return ""

    monkeypatch.setattr(prepare, "run", run)
    options = dict(claw_root=tmp_path, selection_file=selected, prior_selection_file=prior,
                   request=request, destination=destination, branch="campaign/test",
                   receipt=receipt, apply=True)
    return options, target.path, state


def test_prepare_uses_resolved_target_lease_and_actual_receipt(bootstrap):
    options, canonical, state = bootstrap
    request, selected, receipt = (options[key] for key in ("request", "selection_file", "receipt"))
    result = prepare.prepare(**options)
    assert result["head"] == "a" * 40
    assert result["canonical_root"] == str(canonical)
    assert result["inputs"]["request"]["sha256"] == hashlib.sha256(request.read_bytes()).hexdigest()
    assert result["inputs"]["selection"]["sha256"] == hashlib.sha256(selected.read_bytes()).hexdigest()
    assert result == json.loads(receipt.read_bytes())
    assert state["lease"] is False
    with pytest.raises(ValueError, match="Fresh destination"):
        prepare.prepare(**options)


def test_archived_cli_writes_nothing(bootstrap, tmp_path):
    options, _, _ = bootstrap
    # A Git invocation, even a probe, would leave evidence in the snapshot.
    git = tmp_path / "git"
    git.write_text("#!/bin/sh\n: > git-invoked\nexit 1\n")
    git.chmod(0o700)
    env = {"PATH": str(tmp_path), "HOME": str(tmp_path), "PYTHONPATH": str(ROOT / "src"),
           "OPENCLAW_WORKSPACE": str(tmp_path / "workspace"), "TMPDIR": str(tmp_path)}
    former_args = ["--apply"]
    for key, value in options.items():
        if key != "apply":
            former_args.extend(["--" + key.replace("_", "-"), str(value)])

    def snapshot():
        return {p.relative_to(tmp_path): p.read_bytes() if p.is_file() else None
                for p in tmp_path.rglob("*")}

    before = snapshot()
    for args in (former_args, [], ["--help"], ["--apply"]):
        result = subprocess.run([sys.executable, "-B", "-s", DIRECTORY / "prepare_coordinator.py", *args],
                                env=env, cwd=tmp_path, capture_output=True, text=True, timeout=10)
        assert snapshot() == before
        assert result.returncode == 1 and not result.stdout
        assert result.stderr == "Historical record only. See README.md and PROVENANCE.json.\n"
