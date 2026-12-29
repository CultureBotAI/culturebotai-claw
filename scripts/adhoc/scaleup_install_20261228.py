"""2026-12-28, #1254/#1537. Preview and install ScaleupMech's 22 governed files.

Set SCALEUPMECH_ROOT to the absolute path of the primary main checkout.
Inputs are the reviewed native main and #1536 source. Prepare an isolated
branch, dry run, apply only after protected binding, or check. Never push.
The native dependency and lockfile are separate, reviewed native edits.
"""
import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

KEY = "scaleupmech"
BRANCH = "admit-1254"
NATIVE = "9152d1bca15f2f15419a2c59ff51b1cd0f6880c8"
PIN = "80c13d234d7cd0a71878da93797129f46c46121c"
ORIGIN = "https://github.com/CultureBotAI/ScaleupMech.git"


def git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args],
                                   cwd=root, text=True, timeout=90).strip()


def verify(root):
    from plugins.repository_settings import RepositorySettings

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


def verify_binding():
    """Check the imported authority and the exact bytes authorized for this install."""
    from kg_microbe_governance import scaleup_transition

    module = "src/kg_microbe_governance/scaleup_transition.py"
    source = ROOT / "src/kg_microbe_governance/releases/scaleupmech-infrastructure-source-manifest.json"
    if (Path(scaleup_transition.__file__).resolve() != ROOT / module
            or scaleup_transition.PUBLIC_SOURCE != PIN
            or scaleup_transition.SOURCE_MANIFEST_SHA256 != hashlib.sha256(source.read_bytes()).hexdigest()
            or git(ROOT, "show", "origin/main:" + module) != (ROOT / module).read_text().strip()):
        raise SystemExit("Install the reviewed protected source binding first")


def main():
    from plugins.lock_manager import LockManager

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "plan", "install", "check"))
    action = parser.parse_args().action
    clone = Path(os.environ.get("SCALEUPMECH_ROOT", ""))
    if not clone.is_absolute() or clone.resolve() != clone or not clone.is_dir():
        raise SystemExit("Set SCALEUPMECH_ROOT to the absolute primary checkout")
    work = clone.parent / BRANCH
    env = dict(os.environ, SCALEUPMECH_ROOT=str(work), PYTHONPATH=str(ROOT / "src"))
    with LockManager().lock(KEY, "scaleup-admission-" + action, timeout=600):
        if verify(clone) or git(clone, "branch", "--show-current") != "main":
            raise SystemExit("Review the primary checkout first")
        if git(clone, "ls-remote", "--heads", "origin", "main") != NATIVE + "\trefs/heads/main":
            raise SystemExit("Native main advanced")
        if action == "prepare":
            if work.exists() or work.is_symlink():
                raise SystemExit("Worktree already exists")
            git(clone, "worktree", "add", "-b", BRANCH, str(work), NATIVE)
        dirty = verify(work)
        if git(work, "rev-parse", "--path-format=absolute", "--git-common-dir") != git(
                clone, "rev-parse", "--path-format=absolute", "--git-common-dir"):
            raise SystemExit("Not a worktree of the configured repository")
        if git(work, "branch", "--show-current") != BRANCH:
            raise SystemExit("Unexpected branch")
        if action in ("prepare", "install") and (dirty or git(work, "rev-parse", "HEAD") != NATIVE):
            raise SystemExit("Need the pristine reviewed worktree")
        if action == "prepare":
            print(work, NATIVE)
            return
        if action == "install":
            verify_binding()
        command = [Path(sys.executable).parent / "kg-microbe-governance",
                   "check" if action == "check" else "sync", "--repository", KEY,
                   "--target-root", work, "--ref", PIN, "--json"]
        subprocess.run(command + (["--apply"] if action == "install" else []),
                       check=True, cwd=ROOT, env=env, timeout=480)


if __name__ == "__main__":
    main()
