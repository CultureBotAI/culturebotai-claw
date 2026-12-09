"""Small physical rollback controls for the private M1 replay compactor (#1393)."""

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
