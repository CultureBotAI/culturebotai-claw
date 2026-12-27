"""Write RNATraitsMech's sealed admission declaration and source snapshot (#1520), 2026-12-27.

Run in a clean claw checkout. Input: the published registration commit, whose
governed manifest RNATraitsMech installs. Output: the two rnatraitsmech files in
src/kg_microbe_governance/releases/. The declaration can never change after it
reaches main, so an existing file is an error.
"""
import argparse
import json
import subprocess
from pathlib import Path

import yaml

from kg_microbe_governance.artifacts.scripts.check_vendored_sync import (
    CANONICAL_MANIFEST_PATH,
    parse_manifest,
)
from kg_microbe_governance.consumer_admission import SPECS
from kg_microbe_governance.cycle_release_audit import FLEET_PATH, RELEASE_PATH
from kg_microbe_governance.infrastructure_admission import (
    ADMISSION_PATH,
    ADMITTED_CAPABILITIES,
    HISTORICAL_MANIFEST_PATH,
    canonical_sha,
    sha,
)

KEY = "rnatraitsmech"
# RNATraitsMech main when claw first inspected it, from the candidate entry (#1513).
FIRST_INSPECTED_MAIN = "873e12a32849eeae15c01238328cab8fa481c2bb"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_ref", help="full published commit that registers rnatraitsmech")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]

    def git(*command: str) -> bytes:
        return subprocess.check_output(["git", "--no-replace-objects", "-C", str(root), *command])

    if git("rev-parse", "--verify", args.source_ref + "^{commit}").decode().strip() != args.source_ref:
        raise SystemExit("Give the full commit ID")
    if not git("branch", "--remotes", "--contains", args.source_ref).strip():
        raise SystemExit("Publish the source commit first")
    spec = next(item for item in SPECS if item.consumer.key == KEY)
    snapshot = git("show", f"{args.source_ref}:{CANONICAL_MANIFEST_PATH}")
    if KEY not in parse_manifest(snapshot).consumers:
        raise SystemExit("The source commit does not register rnatraitsmech")

    entry = yaml.safe_load((root / FLEET_PATH).read_bytes())["mechs"][KEY]
    # Seal the 28 capabilities the gate compares after the catalogue grows.
    # taxon_links joined later, and the gate still requires it to stay off.
    capabilities = {name: value for name, value in entry["capabilities"].items() if name in ADMITTED_CAPABILITIES}
    historical = (root / HISTORICAL_MANIFEST_PATH).read_bytes()
    policy = {
        "version": 1,
        "admission_id": spec.admission_id,
        "authority": "infrastructure_only",
        "consumer": {"key": KEY, "github": spec.consumer.github, "package_path": spec.consumer.package_path},
        "source_ref": args.source_ref,
        "source_manifest_sha256": sha(snapshot),
        "bootstrap_main_ref": FIRST_INSPECTED_MAIN,
        "fleet_entry_sha256": canonical_sha({**entry, "capabilities": capabilities}),
        "historical_declaration_sha256": sha((root / RELEASE_PATH).read_bytes()),
        "historical_manifest_sha256": sha(historical),
        "edge_declaration_sha256": sha((root / ADMISSION_PATH).read_bytes()),
        "required_artifacts": sorted(a.artifact_id for a in parse_manifest(historical).artifacts if not a.consumers),
    }
    with (root / spec.snapshot).open("xb") as output:
        output.write(snapshot)
    with (root / spec.declaration).open("x") as output:
        output.write(json.dumps(policy, indent=2) + "\n")
    print(f"{KEY}: {len(policy['required_artifacts'])} files at {args.source_ref}")


if __name__ == "__main__":
    main()
