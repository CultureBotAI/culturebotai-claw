"""Report workflow and skill counts for the Mech standard's five local origin/main trees."""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

import yaml

from kg_microbe_fleet import require_mech_roots
from kg_microbe_fleet.roots import MechRootError

ROOT = Path(__file__).resolve().parents[1]

# The guide names these five as its historical sample, even as the fleet grows.
DERIVED_FROM = (
    "CultureMech",
    "MediaIngredientMech",
    "CommunityMech",
    "TraitMech",
    "ProteinTraitsMech",
)


def _checkout_disables_credentials(workflow: str) -> bool:
    jobs = yaml.safe_load(workflow)["jobs"]
    return any(
        step.get("uses", "").startswith("actions/checkout@")
        and str(step.get("with", {}).get("persist-credentials")).lower() == "false"
        for job in jobs.values()
        for step in job.get("steps", [])
    )


def report_counts(*, claw_root: Path) -> None:
    """Count each workflow once and all tracked files under .claude/skills/."""
    roots = require_mech_roots(*(name.lower() for name in DERIVED_FROM), claw_root=claw_root)
    workflows = matching = 0
    skill_counts = []
    revisions = []
    for name in DERIVED_FROM:
        git = ["git", "-C", str(roots[name.lower()])]
        revision = subprocess.check_output(
            [*git, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}"], text=True
        ).strip()
        revisions.append(f"{name} {revision}")
        paths = subprocess.check_output(
            [
                *git, "ls-tree", "-r", "--name-only", "-z", revision, "--",
                ".github/workflows/", ".claude/skills/",
            ],
            text=True,
        ).split("\0")
        skill_counts.append(sum(path.startswith(".claude/skills/") for path in paths))
        for path in paths:
            if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
                workflows += 1
                source = subprocess.check_output([*git, "show", f"{revision}:{path}"], text=True)
                matching += _checkout_disables_credentials(source)

    print("Local origin/main revisions", *revisions, sep="\n")
    print(f"{matching} of {workflows} workflows disable credential persistence on at least one checkout")
    print(f"{min(skill_counts)}–{max(skill_counts)} skill files per Mech")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        report_counts(claw_root=ROOT)
    except (MechRootError, OSError, ValueError, subprocess.CalledProcessError, yaml.YAMLError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
