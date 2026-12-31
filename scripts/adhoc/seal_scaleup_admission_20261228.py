"""2026-12-28, #1537. Seal the #1536 source and reviewed ScaleupMech fleet entry.

Read the published Git object, historical contracts and local registration.
Preview by default. --apply creates the two new release files exclusively.
"""
import argparse
import json
from pathlib import Path
import subprocess

import yaml

from kg_microbe_governance.artifacts.scripts.check_vendored_sync import CANONICAL_MANIFEST_PATH, parse_manifest
from kg_microbe_governance.consumer_admission import SPECS
from kg_microbe_governance.cycle_release_audit import FLEET_PATH, RELEASE_PATH
from kg_microbe_governance.infrastructure_admission import (
    ADMISSION_PATH, ADMITTED_CAPABILITIES, HISTORICAL_MANIFEST_PATH, canonical_sha, sha,
)
from kg_microbe_governance.private_scaleup_audit import load_policy

ROOT = Path(__file__).resolve().parents[2]
KEY = "scaleupmech"
SOURCE = "80c13d234d7cd0a71878da93797129f46c46121c"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    def git(*argv):
        return subprocess.check_output(["git", "--no-replace-objects", *argv], cwd=ROOT, timeout=60)

    if not git("branch", "--remotes", "--contains", SOURCE).strip():
        raise SystemExit("Verify the published branch first")
    snapshot = git("show", f"{SOURCE}:{CANONICAL_MANIFEST_PATH}")
    if sha(snapshot) != "f70e323df4a6f2fa1ab8569fa1aa776588ce564b02c941e297e7879350e83795":
        raise SystemExit("Unexpected registration")
    spec = next(item for item in SPECS if item.consumer.key == KEY)
    source = parse_manifest(snapshot)
    entry = yaml.safe_load(git("show", f"{SOURCE}:{FLEET_PATH}"))["mechs"][KEY]
    if entry != yaml.safe_load((ROOT / FLEET_PATH).read_bytes())["mechs"][KEY]:
        raise SystemExit("Fleet entry differs from published registration")
    historical = (ROOT / HISTORICAL_MANIFEST_PATH).read_bytes()
    required = sorted(a.artifact_id for a in parse_manifest(historical).artifacts if not a.consumers)
    if len(required) != 22 or required != sorted(a.artifact_id for a in source.artifacts_for(spec.consumer)):
        raise SystemExit("Unexpected obligations")
    caps = {k: v for k, v in entry["capabilities"].items() if k in ADMITTED_CAPABILITIES}
    policy = {
        "version": 1,
        "admission_id": spec.admission_id,
        "authority": "infrastructure_only",
        "consumer": {"key": KEY, "github": spec.consumer.github, "package_path": spec.consumer.package_path},
        "source_ref": SOURCE,
        "source_manifest_sha256": sha(snapshot),
        # Retained as historical provenance only. Public bootstrap is forbidden.
        "bootstrap_main_ref": load_policy()["bootstrap_main_ref"],
        "fleet_entry_sha256": canonical_sha({**entry, "capabilities": caps}),
        "historical_declaration_sha256": sha((ROOT / RELEASE_PATH).read_bytes()),
        "historical_manifest_sha256": sha(historical),
        "edge_declaration_sha256": sha((ROOT / ADMISSION_PATH).read_bytes()),
        "required_artifacts": required,
    }
    outputs = {spec.snapshot: snapshot, spec.declaration: (json.dumps(policy, indent=2) + "\n").encode()}
    for path, content in outputs.items():
        print(path, sha(content))
        if (ROOT / path).exists() or (ROOT / path).is_symlink():
            raise SystemExit(f"Refusing to replace {path}")
    if args.apply:
        if git("branch", "--show-current").strip() != b"feat/scaleup-registration-20261228":
            raise SystemExit("Use the registration branch")
        for path, content in outputs.items():
            with (ROOT / path).open("xb") as stream:
                stream.write(content)
            if (ROOT / path).read_bytes() != content:
                raise SystemExit(f"Failed to verify {path}")


if __name__ == "__main__":
    main()
