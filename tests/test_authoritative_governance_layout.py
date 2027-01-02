"""Fail closed if a retired compatibility authority is reintroduced."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _relative(*parts: str) -> str:
    return Path(*parts).as_posix()


RETIRED_TREE = _relative("shared")
RETIRED_PATHS = (
    RETIRED_TREE,
    _relative("scripts", "audit_idlabel_fleet.sh"),
    _relative("tests", "test_fleet_governance_mirror.py"),
    _relative("prompts", "backlog-loop-goal.md"),
    _relative("tests", "test_skill_frontmatter.py"),
)

# The final two names remain legitimate *downstream targets* in the canonical
# vendored-artifact manifest. Their absence as local paths is the guard; a
# repository-wide string ban would incorrectly reject the authority contract.
# The former shared subtrees and compatibility-audit files have no such live
# meaning and are rejected from operational sources as well as the filesystem.
UNIQUE_RETIRED_REFERENCES = (
    _relative("shared", "history"),
    _relative("shared", "idlabel"),
    _relative("shared", "spoke"),
    _relative("scripts", "audit_idlabel_fleet.sh"),
    _relative("tests", "test_fleet_governance_mirror.py"),
)

TEXT_SUFFIXES = {".js", ".json", ".md", ".py", ".sh", ".toml", ".yaml", ".yml"}
SCAN_ROOTS = (".claude", ".github", "docs", "scripts", "shared", "src", "tests")
ROOT_TEXT_FILES = ("CLAUDE.md", "README.md", "justfile", "pyproject.toml")


def _live_operational_text_files() -> list[Path]:
    files: list[Path] = []
    for root_name in SCAN_ROOTS:
        scan_root = ROOT / root_name
        if not scan_root.exists():
            continue
        for path in scan_root.rglob("*"):
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
                continue
            relative = path.relative_to(ROOT)
            if relative.parts[:2] in {("docs", "archive"), ("docs", "reviews")}:
                continue
            files.append(path)
    files.extend(ROOT / name for name in ROOT_TEXT_FILES if (ROOT / name).is_file())
    return sorted(set(files))


@pytest.mark.parametrize("relative", RETIRED_PATHS)
def test_retired_compatibility_path_is_absent(relative: str) -> None:
    path = ROOT / relative
    if relative == RETIRED_TREE:
        files = subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", relative],
            cwd=ROOT,
        )
        assert not files, f"retired compatibility tree returned: {relative}"
        assert not path.is_file(), f"retired compatibility path returned: {relative}"
    else:
        assert not path.exists(), f"retired compatibility path returned: {relative}"


@pytest.mark.parametrize("tracked", [False, True])
def test_retired_tree_ignores_only_untracked_ignored_files(tmp_path, monkeypatch, tracked):
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    subprocess.run(["git", "init", "-q", "--template="], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("__pycache__/\n")
    cache = tmp_path / "shared/__pycache__/dummy.pyc"
    cache.parent.mkdir(parents=True)
    cache.touch()
    test_retired_compatibility_path_is_absent("shared")

    if tracked:
        subprocess.run(["git", "add", "-f", "--", str(cache)], cwd=tmp_path, check=True)
    else:
        (tmp_path / "shared/returned.py").touch()
    with pytest.raises(AssertionError, match="retired compatibility tree"):
        test_retired_compatibility_path_is_absent("shared")


def test_retired_tree_is_still_rejected_when_only_in_the_index(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    subprocess.run(["git", "init", "-q", "--template="], cwd=tmp_path, check=True)
    tree = tmp_path / "shared"
    tree.mkdir()
    (tree / "live.py").touch()
    subprocess.run(["git", "add", "--", "shared/live.py"], cwd=tmp_path, check=True)
    tree.rename(tmp_path / "moved")
    with pytest.raises(AssertionError, match="retired compatibility tree"):
        test_retired_compatibility_path_is_absent("shared")


def test_live_operational_sources_do_not_reference_unique_retired_paths() -> None:
    references: list[str] = []
    for path in _live_operational_text_files():
        text = path.read_text(encoding="utf-8")
        for retired in UNIQUE_RETIRED_REFERENCES:
            if retired in text:
                references.append(f"{path.relative_to(ROOT)} -> {retired}")
    assert not references, "retired compatibility references remain:\n" + "\n".join(references)
