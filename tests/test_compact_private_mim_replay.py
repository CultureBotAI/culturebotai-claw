"""Small physical rollback controls for the private M1 replay compactor (#1393)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/adhoc"))
import compact_private_mim_replay_1389 as compactor


@pytest.mark.parametrize("failure", ["replace", "post-install"])
def test_failed_install_restores_single_original_inode(tmp_path, monkeypatch, failure):
    path = tmp_path / "evidence.bin"
    stage = tmp_path / "stage"
    backup = tmp_path / "backup"
    path.write_bytes(b"immutable evidence")
    stage.write_bytes(path.read_bytes())
    original = path.stat()
    candidate = stage.stat()
    expected = compactor.digest(path)
    sha = compactor.digest

    if failure == "replace":

        def refuse(src, dst):
            raise OSError("forced installation refusal")

        monkeypatch.setattr(compactor.os, "replace", refuse)
    else:

        def reject_new(p):
            if p == path and p.stat().st_ino == candidate.st_ino:
                return "failed"
            return sha(p)

        monkeypatch.setattr(compactor, "digest", reject_new)

    with pytest.raises((OSError, ValueError)):
        compactor.install(path, stage, backup, original, candidate, expected)
    assert path.stat().st_ino == original.st_ino
    assert path.stat().st_nlink == 1
    assert sha(path) == expected
    assert not backup.exists()


def test_replay_requires_explicit_inputs(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["replay", "plan"])
    monkeypatch.setattr(compactor, "inventory", lambda *args: pytest.fail("unexpected input read"))
    with pytest.raises(SystemExit) as error:
        compactor.main()
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert "--mim-root" in message and "--generation-manifest" in message


def test_verify_reads_the_selected_tree_and_checks_the_manifest_pin(tmp_path, monkeypatch, capsys):
    mim = tmp_path / "reconstructed"
    (mim / compactor.RELATIVE).mkdir(parents=True)
    source = mim / "input"
    source.write_bytes(b"fixture")
    manifest = tmp_path / "generation.json"
    manifest.write_text("{}")
    monkeypatch.setattr(sys, "argv", ["replay", "verify", "--mim-root", str(mim),
                                      "--generation-manifest", str(manifest)])
    monkeypatch.setattr(sys, "platform", "darwin")
    # The real reader refuses these bytes before using the manifest.
    with pytest.raises(ValueError, match="Unexpected native generation manifest"):
        compactor.main()

    def check_inputs(mim_root, manifest_path):
        assert mim_root == mim and manifest_path == manifest
        return {"input": compactor.digest(source)}

    monkeypatch.setattr(compactor, "inventory", check_inputs)
    compactor.main()
    assert json.loads(capsys.readouterr().out) == {
        "original_mim_inputs_verified": 1, "logical_bytes": len(b"fixture")
    }
