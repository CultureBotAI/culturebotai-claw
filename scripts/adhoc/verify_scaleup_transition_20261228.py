"""CLAW #1254 and #1229, 2026-12-28. Check the existing governed install
against immutable Git trees. Write a review-only public candidate and evidence
under docs/reviews. No live policy changes or downstream writes.
"""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import yaml

from kg_microbe_governance.artifacts.scripts.check_vendored_sync import parse_manifest
from kg_microbe_governance.infrastructure_admission import NATIVE_TESTS
from kg_microbe_governance.private_scaleup_audit import load_policy

ROOT = Path(__file__).resolve().parents[2]
REPO = "CultureBotAI/ScaleupMech"
REV = "9152d1bca15f2f15419a2c59ff51b1cd0f6880c8"
TREE = "8cc127f1ed4f43727ecf7d6d72ee2c8a9e26b570"
BASE = "67d47940aa9e94e5dd783f8e514b6628bdfcc0cd"
PIN = "88e719d5480d0008d6ce082510dcd066775f232b"
MANIFEST = "src/kg_microbe_governance/vendored_artifacts.json"
KEY = "scaleupmech"
OUT = ROOT / "docs/reviews/2026-12-28-scaleup-admission"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_retained(result):
    """Compare the review evidence with the protected installation inventory.

    This establishes file equivalence only. It cannot authorize a checkout,
    issue a private receipt or grant a public audit exemption.
    """
    policy = load_policy()
    for field, ref in (("repository", "repository"), ("repository_id", "repository_id"),
                       ("installed_pin", "source_ref"), ("installed_manifest_sha256", "source_manifest_sha256")):
        require(result[field] == policy[ref], f"Retained policy mismatch at {field}")
    require((result["native_revision"], result["tree"], result["comparison_revision"]) == (REV, TREE, BASE),
            "Revision mismatch")
    expected = sorted((a["id"], a["target"], a["sha256"], "10" + a["mode"]) for a in policy["artifacts"])
    actual = sorted((a["id"], a["path"], a["installed_sha256"], a["mode"]) for a in result["files"])
    require(actual == expected, "Incomplete or changed installation")


def git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", root, *args])


def blob(root, rev, path):
    return git(root, "show", f"{rev}:{path}")


def live():
    def api(path):
        return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}" + path]))
    meta = api("")
    require((meta["id"], meta["full_name"], meta["visibility"], meta["default_branch"]) ==
            (1450887724, REPO, "public", "main"), "Repository identity or visibility changed")
    commit = api("/commits/main")
    require((commit["sha"], commit["commit"]["tree"]["sha"]) == (REV, TREE), "Main moved")


def inventory(root):
    require(git(root, "remote", "get-url", "--all", "origin").decode().strip() ==
            f"https://github.com/{REPO}.git", "Unexpected origin")
    require(git(root, "rev-parse", "HEAD").decode().strip() == REV, "Recheck the native revision")
    require(git(root, "rev-parse", REV + "^{tree}").decode().strip() == TREE, "Unexpected root tree")
    raw = blob(ROOT, PIN, MANIFEST)
    historical = parse_manifest(raw)
    member = historical.consumer_for(KEY)
    require((member.github, member.package_path) == (REPO, "src/scaleupmech"), "Wrong pin owner")
    current = parse_manifest(blob(ROOT, BASE, MANIFEST))
    require(historical.pin_path == current.pin_path and
            blob(root, REV, historical.pin_path) == (PIN + "\n").encode(), "Unexpected installed pin")
    current_rows = {a.artifact_id: a for a in current.artifacts if not a.consumers or a.artifact_id in NATIVE_TESTS}
    old_rows = {a.artifact_id: a for a in historical.artifacts_for(member)}
    require(old_rows.keys() == current_rows.keys() and len(old_rows) == 22, "Reassess applicable files")
    files = {}
    for info in git(root, "ls-tree", "-r", "-z", REV).decode().split("\0"):
        if info:
            meta, path = info.split("\t", 1)
            files[path] = meta.split()
    require(files[historical.pin_path][:2] == ["100644", "blob"], "Pin must be a regular file")
    rows = []
    for key, old in sorted(old_rows.items()):
        new = current_rows[key]
        path = old.target.replace("{package_path}", member.package_path)
        require(path == new.target.replace("{package_path}", member.package_path), "Target moved")
        mode, kind, oid = files[path]
        content = blob(root, REV, path)
        require(kind == "blob" and mode == f"100{old.mode:03o}", f"Unexpected mode on {path}")
        require(hashlib.sha256(content).hexdigest() == old.sha256 and
                content == blob(ROOT, PIN, old.source), f"Installed file differs from its pin at {path}")
        require(hashlib.sha256(blob(ROOT, BASE, new.source)).hexdigest() == new.sha256, "Canonical drift")
        rows.append(dict(id=key, path=path, git_blob=oid, mode=mode, installed_sha256=old.sha256,
                         proposed_sha256=new.sha256, proposed_mode=f"100{new.mode:03o}",
                         requires_update=old.sha256 != new.sha256 or old.mode != new.mode))
    records = sorted(p for p in files if p.startswith("data/scale_transfers/") and p.endswith(".yaml"))
    require(not records, "Review the new records before describing an empty registry")
    return dict(repository=REPO, repository_id=1450887724, public=True, native_revision=REV,
                tree=TREE, installed_pin=PIN, comparison_revision=BASE, tracked_records=records,
                installed_manifest_sha256=hashlib.sha256(raw).hexdigest(), files=rows)


def candidate():
    proposal = yaml.safe_load(blob(ROOT, BASE, "docs/reviews/2026-11-15-scaleup-admission/candidate.yaml"))
    entry = proposal["manifest_entry"]
    entry.pop("tags", None)
    proposal.update(evidence_revision=REV, public_projection_tags=[])
    entry["capabilities"]["page_budgets"]["reason"] = (
        "A public site and an empty record tree are deployed. Measure a populated build before setting budgets.")
    proposal["admission_holds"] = [
        "Require a separately reviewed public audit transition and preserve the private policy for historical pins.",
        "Install a published canonical registration in a reviewed native PR and verify every governed file on main.",
        "Seal the source and pass the protected fleet audit before reporting membership.",
    ]
    fleet = yaml.safe_load(blob(ROOT, BASE, "src/kg_microbe_fleet/fleet.yaml"))
    require(entry["github"] == REPO and proposal["manifest_key"] == KEY, "Wrong candidate")
    require(set(entry["capabilities"]) == set(fleet["capability_catalogue"]), "Recheck the catalogue")
    require([k for k, v in entry["capabilities"].items() if v["status"] == "enabled"] == ["vendored_sync"],
            "Only governed files are in scope")
    return proposal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    live()
    result = inventory(args.native)
    check_retained(result)
    draft = candidate()
    live()
    print("Matched 22 installed files. Updates required for", [r["id"] for r in result["files"] if r["requires_update"]])
    if args.verify:
        require(json.loads((OUT / "evidence.json").read_text()) == result, "Evidence differs")
        require(yaml.safe_load((OUT / "candidate.yaml").read_text()) == draft, "Candidate differs")
        print("Verified review evidence and public candidate")
    if args.write:
        OUT.mkdir(exist_ok=False)
        (OUT / "candidate.yaml").write_text(yaml.safe_dump(draft, sort_keys=False))
        (OUT / "evidence.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
