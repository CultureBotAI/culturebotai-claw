"""CLAW #1507, Dec 28 2026. Prepare the governed-only GapMech worktree,
report planned files, or install the reviewed registration with the official
synchronizer. Input is a clean clone in .temp/GapMech. No pushes or merges.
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

CLONE = ROOT / ".temp/GapMech"
WORK = ROOT / ".temp/native/GapMech/admit-1507"
MAIN = "a9feb35f66ed54632888cafc9c866ff42bb442d8"
PIN = "13e804579c96308047a1c2665bcc016b4b56596b"
ORIGIN = "https://github.com/CultureBotAI/GapMech.git"


def git(path, *args):
    return subprocess.check_output(["git", *args], cwd=path, text=True, timeout=60).strip()


def verify(path):
    target = RepositorySettings.from_environment(environ={"GAPMECH_ROOT": str(path)}).get_target("gapmech")
    if target.path != path or git(path, "rev-parse", "--show-toplevel") != str(path):
        raise ValueError("Unexpected root")
    for opts in ([], ["--push"]):
        if git(path, "remote", "get-url", *opts, "--all", "origin") != ORIGIN:
            raise ValueError("Unexpected origin")
    if git(path, "rev-parse", "HEAD") != MAIN or git(path, "rev-parse", "origin/main") != MAIN:
        raise ValueError("Recheck native main before continuing")
    return git(path, "status", "--porcelain", "-uall")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "plan", "install", "check"))
    action = parser.parse_args().action
    env = dict(os.environ, MECH_WORKTREES=str(ROOT / ".temp/native"), GAPMECH_ROOT=str(CLONE))
    bin_dir = Path(sys.executable).parent
    subprocess.run([bin_dir / "openclaw-cli", "config", "validate"], cwd=ROOT, env=env, check=True)
    with LockManager().lock("gapmech", "gapmech-admission-" + action, timeout=600):
        if action == "prepare":
            if verify(CLONE) or WORK.exists():
                raise ValueError("Need a clean clone and unused worktree")
            subprocess.run(["just", "worktree", "admit-1507"], cwd=CLONE, env=env, check=True, timeout=90)
        dirty = verify(WORK)
        if git(WORK, "branch", "--show-current") != "admit-1507":
            raise ValueError("Unexpected branch")
        if dirty and action == "install":
            raise ValueError("Refusing changes to a dirty worktree")
        if action != "prepare":
            cmd = [bin_dir / "kg-microbe-governance", "check" if action == "check" else "sync",
                   "--repository", "gapmech", "--target-root", WORK, "--ref", PIN]
            subprocess.run(cmd + (["--apply"] if action == "install" else []),
                           cwd=ROOT, env=dict(env, GAPMECH_ROOT=str(WORK)), check=True, timeout=480)


if __name__ == "__main__":
    main()
