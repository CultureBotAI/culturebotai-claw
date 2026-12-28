"""2026-12-28, #1254/#1537. Preview and install ScaleupMech's 22 governed files.

Inputs are the reviewed native main and #1536 source. Prepare an isolated
branch, dry run, apply only after protected binding, or check. Never push.
The native dependency and lockfile are separate, reviewed native edits.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from plugins.lock_manager import LockManager
from plugins.repository_settings import RepositorySettings

KEY = "scaleupmech"
PARENT = Path.home() / "agent-work/ScaleupMech"
CLONE = PARENT / "main"
BRANCH = "admit-1254"
WORK = PARENT / BRANCH
NATIVE = "9152d1bca15f2f15419a2c59ff51b1cd0f6880c8"
PIN = "80c13d234d7cd0a71878da93797129f46c46121c"
ORIGIN = "https://github.com/CultureBotAI/ScaleupMech.git"


def git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args],
                                   cwd=root, text=True, timeout=90).strip()


def verify(root):
    target = RepositorySettings.from_environment(environ={"SCALEUPMECH_ROOT": str(root)}).get_target(KEY)
    if target.path != root or root.resolve() != root or git(root, "rev-parse", "--show-toplevel") != str(root):
        raise SystemExit("Unexpected repository path")
    target.open().close()
    for flags in ([], ["--push"]):
        if git(root, "remote", "get-url", *flags, "--all", "origin") != ORIGIN:
            raise SystemExit("Unexpected native remote")
    if git(root, "rev-parse", "refs/remotes/origin/main") != NATIVE:
        raise SystemExit("Reassess the reviewed native revision")
    return git(root, "status", "--porcelain", "-uall")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "plan", "install", "check"))
    action = parser.parse_args().action
    env = dict(os.environ, SCALEUPMECH_ROOT=str(WORK), PYTHONPATH=str(ROOT / "src"))
    with LockManager().lock(KEY, "scaleup-admission-" + action, timeout=600):
        if verify(CLONE) or git(CLONE, "branch", "--show-current") != "main":
            raise SystemExit("Review the primary checkout first")
        if git(CLONE, "ls-remote", "--heads", "origin", "main") != NATIVE + "\trefs/heads/main":
            raise SystemExit("Native main advanced")
        if action == "prepare":
            if WORK.exists() or WORK.is_symlink():
                raise SystemExit("Worktree already exists")
            git(CLONE, "worktree", "add", "-b", BRANCH, str(WORK), NATIVE)
        dirty = verify(WORK)
        if git(WORK, "branch", "--show-current") != BRANCH:
            raise SystemExit("Unexpected branch")
        if action in ("prepare", "install") and (dirty or git(WORK, "rev-parse", "HEAD") != NATIVE):
            raise SystemExit("Need the pristine reviewed worktree")
        if action == "prepare":
            print(WORK, NATIVE)
            return
        if action == "install":
            from kg_microbe_governance import scaleup_transition
            module = "src/kg_microbe_governance/scaleup_transition.py"
            if (scaleup_transition.PUBLIC_SOURCE != PIN
                    or git(ROOT, "show", "origin/main:" + module) != (ROOT / module).read_text().strip()):
                raise SystemExit("Install the reviewed protected source binding first")
        command = [Path(sys.executable).parent / "kg-microbe-governance",
                   "check" if action == "check" else "sync", "--repository", KEY,
                   "--target-root", WORK, "--ref", PIN, "--json"]
        subprocess.run(command + (["--apply"] if action == "install" else []),
                       check=True, cwd=ROOT, env=env, timeout=480)


if __name__ == "__main__":
    main()
