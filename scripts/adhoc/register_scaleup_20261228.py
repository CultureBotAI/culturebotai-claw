"""CLAW #1254, Dec 28 2026. Stage the governed-only ScaleupMech registration.

Input is the verified December candidate and the approved file inventory in
CLAW #1531. Preview by default. --apply writes the two canonical manifests and
their integration metadata in an isolated CLAW branch, never a native checkout.
For a merge from main after GapMech, select main's versions of the eight
generated inputs first. --base must match both MERGE_HEAD and origin/main.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import yaml

from kg_microbe_fleet import parse_fleet_manifest
from kg_microbe_governance.artifacts.scripts.check_vendored_sync import parse_manifest
from kg_microbe_governance.infrastructure_admission import NATIVE_TESTS

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = "2c78f53d480a7091949f41d689ea4a75aef58aa8"
REGISTRATION = "80c13d234d7cd0a71878da93797129f46c46121c"
DIRECTORY = "docs/reviews/2026-12-28-scaleup-admission"
KEY = "scaleupmech"
NATIVE = "9152d1bca15f2f15419a2c59ff51b1cd0f6880c8"
FLEET = "src/kg_microbe_fleet/fleet.yaml"
MANIFEST = "src/kg_microbe_governance/vendored_artifacts.json"
QUEUE = "src/kg_microbe_merge_queue/policy.json"


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=ROOT, timeout=60)


def require(ok, explanation):
    if not ok:
        raise SystemExit(explanation)


def render(base="HEAD"):
    proposal = yaml.safe_load(git("show", f"{CANDIDATE}:{DIRECTORY}/candidate.yaml"))
    inventory = git("show", f"{CANDIDATE}:{DIRECTORY}/evidence.json")
    require(hashlib.sha256(inventory).hexdigest() ==
            "44600447c22befe11c5af28be6eb611cae10adbf1572eaefb67f61edefecd977", "Wrong evidence")
    evidence = json.loads(inventory)
    entry = proposal["manifest_entry"]
    require(proposal["authority"] == "review_only" and proposal["manifest_key"] == KEY
            and proposal["evidence_revision"] == evidence["native_revision"] == NATIVE
            and entry["github"] == evidence["repository"] == "CultureBotAI/ScaleupMech"
            and not entry.get("tags") and proposal["public_projection_tags"] == [], "Wrong identity")
    require(not entry["serialization"]["verified"] and
            [k for k, v in entry["capabilities"].items() if v["status"] == "enabled"] == ["vendored_sync"],
            "Unexpected execution capability")
    out = {}

    def read(path):
        return git("show", f"{base}:{path}").decode()

    def replace_once(path, old, new):
        before = read(path)
        require(before.count(old) == 1 and new not in before, f"Recheck {path}")
        out[path] = before.replace(old, new)

    def append_yaml(path, value):
        block = yaml.safe_dump({KEY: value}, sort_keys=False, width=10000, allow_unicode=True)
        out[path] = read(path) + "\n" + "".join("  " + line + "\n" for line in block.splitlines())

    doc = json.loads(read(MANIFEST))
    require(KEY not in doc["consumers"] and KEY not in yaml.safe_load(read(FLEET))["mechs"],
            "Already registered")
    doc["consumers"][KEY] = {k: entry[k] for k in ("github", "package_path")}
    for row in doc["artifacts"]:
        if row["id"] in NATIVE_TESTS:
            row["consumers"].append(KEY)
    out[MANIFEST] = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    manifest = parse_manifest(out[MANIFEST].encode())
    files = manifest.artifacts_for(manifest.consumer_for(KEY))
    expected = {(r["id"], r["path"], r["proposed_mode"], r["proposed_sha256"]) for r in evidence["files"]}
    actual = {(a.artifact_id, a.target.format(package_path=entry["package_path"]),
               f"100{a.mode:03o}", a.sha256) for a in files}
    require(len(actual) == 22 and actual == expected, "Unexpected public governance profile")
    for a in files:
        require(hashlib.sha256(git("show", base + ":" + a.source)).hexdigest() == a.sha256,
                f"Canonical payload changed for {a.artifact_id}")
    append_yaml(FLEET, entry)
    fleet = parse_fleet_manifest(yaml.safe_load(out[FLEET]), Path(FLEET))
    require(fleet.public().get(KEY).github == entry["github"], "Public projection mismatch")
    queue = json.loads(read(QUEUE))
    require(KEY not in queue, "Existing queue declaration")
    queue[KEY] = proposal["merge_queue_candidate"]
    out[QUEUE] = json.dumps(queue, indent=2, ensure_ascii=False) + "\n"
    out[".env.example"] = read(".env.example") + "SCALEUPMECH_ROOT=/absolute/path/to/ScaleupMech\n"
    replace_once("src/kg_microbe_config/openclaw_config.yaml", "\nagents:\n",
                 """
  scaleupmech:
    path: ${SCALEUPMECH_ROOT}
    type: python
    package_manager: uv
    task_runner: just
    description: "Evidence about microbial cultivation across process scales"

agents:
""")
    replace_once("src/kg_microbe_fleet/schema/fleet_pull.yaml", "\n  FleetPullStatusEnum:",
                 "      scaleupmech:\n        description: ScaleupMech repository.\n\n  FleetPullStatusEnum:")
    replace_once("src/kg_microbe_research/schema/research.yaml", "\n  ProviderEnum:",
                 "      ScaleupMech:\n\n  ProviderEnum:")
    append_yaml("src/kg_microbe_embeddings/rollout.yaml", {
        "revision": NATIVE, "native": "no_pipeline_in_audited_source",
        "evidence": ["src/scaleupmech/schema/scaleupmech.yaml", "src/scaleupmech/validate.py",
                     "src/scaleupmech/pages.py"],
        "sets": {"record-text": {"modality": "text", "representation": "whole_record",
                                 "entity_type": "scale_transfer", "state": "planned",
                                 "notes": "The reviewed native inventory has no committed scale transfers."}},
        "actions": ["Evaluate a text map when enough reviewed scale-transfer records exist."],
        "tracking": ["https://github.com/CultureBotAI/culturebotai-claw/issues/426"],
    })
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--base", help="Full protected main commit for a post-GapMech merge")
    args = parser.parse_args()
    base = args.base or "HEAD"
    if args.base:
        require(len(base) == 40 and all(c in "0123456789abcdef" for c in base), "Use a full SHA")
        if args.apply:
            require(git("rev-parse", "MERGE_HEAD").decode().strip() == base ==
                    git("rev-parse", "origin/main").decode().strip(), "Merge the checked main tip")
    outputs = render(base)
    if args.base:
        members = yaml.safe_load(outputs[FLEET])["mechs"]
        require("gapmech" in members and members[KEY] ==
                yaml.safe_load(git("show", f"{REGISTRATION}:{FLEET}"))["mechs"][KEY],
                "Integration must retain GapMech and the sealed ScaleupMech entry")
    for name, data in outputs.items():
        print(name, len(data.encode()))
        if args.apply:
            require(git("branch", "--show-current").strip() == b"feat/scaleup-registration-20261228",
                    "Use the registration branch")
            require(git("show", base + ":" + name) == (ROOT / name).read_bytes(), f"Dirty file {name}")
    if args.apply:
        for name, data in outputs.items():
            (ROOT / name).write_text(data)
            require((ROOT / name).read_text() == data, f"Missing {name}")
