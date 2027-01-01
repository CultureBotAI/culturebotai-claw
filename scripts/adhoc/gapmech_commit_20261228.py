"""CLAW #1507, 2026-12-28. Commit only the reviewed GapMech admission paths
in the dedicated worktree under the repository lock. No remote writes.
"""
import json
import subprocess
from gapmech_install_20261228 import LockManager, WORK, ROOT, PIN, git, verify

release = ROOT / "src/kg_microbe_governance/releases/gapmech-infrastructure-admission-v1.json"
declaration = json.loads(release.read_text())
assert declaration["source_ref"] == PIN
native = {
    "tests/test_schema.py", "src/gapmech/schema/gapmech.yaml", "justfile", "pyproject.toml",
    ".claude/skills/review-record/SKILL.md", "CLAUDE.md", "docs/record-review-profile.md",
    "conf/record_review.yaml", ".github/workflows/vendored-sync.yaml", "scripts/.vendored_canon_ref",
}
manifest = json.loads(git(ROOT, "show", PIN + ":src/kg_microbe_governance/vendored_artifacts.json"))
targets = {row["id"]: row["target"] for row in manifest["artifacts"]}
paths = native | {targets[key].format(package_path=declaration["consumer"]["package_path"])
                  for key in declaration["required_artifacts"]}
assert len(paths) == len(native) + 22
with LockManager().lock("gapmech", "commit-native-admission", timeout=180):
    verify(WORK)
    assert git(WORK, "branch", "--show-current") == "admit-1507"
    assert not git(WORK, "diff", "--cached", "--name-only")
    git(WORK, "add", "--", *sorted(paths))
    git(WORK, "diff", "--cached", "--check")
    actual = set(git(WORK, "diff", "--cached", "--name-only").splitlines())
    assert native <= actual <= paths
    subprocess.run(["git", "commit", "-m", "Install the CLAW question registry contracts and verify the pinned source"],
                   cwd=WORK, check=True, timeout=100)
    print(git(WORK, "rev-parse", "HEAD"))
