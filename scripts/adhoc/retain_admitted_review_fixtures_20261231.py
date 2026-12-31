"""Retain three pre-rename Git blobs for the sealed admissions (#1556, 2026-12-31).

Inputs are local Git, six admission policies and their sealed manifests.
Print a plan by default. Only --apply adds missing fixtures and provenance.
"""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASES = ROOT / "src/kg_microbe_governance/releases"
PROVENANCE = ROOT / "tests/fixtures/admitted-source-provenance.json"
# Older source commits may be absent in shallow clones. Authenticate the
# identical blobs here against each admission, retaining the original refs.
REVISION = "d55e8783a38abd342d7bf6d794698521611de35b"
EDGE = ("edgemech", "cofactormech", "assaymech")
NATIVE = ("gapmech", "rnatraitsmech", "scaleupmech")
TARGETS = (
    ("scripts/record_review.py", "edgemech", EDGE + NATIVE),
    ("tests/test_record_review_contract.py", "edgemech", EDGE + NATIVE),
    ("scripts/check_vendored_sync.py", "native", NATIVE),
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(records):
    additions = []
    missing = {}
    for relative, folder, consumers in TARGETS:
        source = f"src/kg_microbe_governance/artifacts/{relative}"
        fixture = f"tests/fixtures/{folder}-admitted-source/{Path(source).name}"
        target = ROOT / fixture
        obj = f"{REVISION}:{source}"
        blob = subprocess.check_output(["git", "rev-parse", obj], cwd=ROOT, text=True).strip()
        data = subprocess.check_output(["git", "cat-file", "blob", blob], cwd=ROOT)
        if hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() != blob:
            raise ValueError(f"Git blob mismatch for {source}")
        if target.is_symlink() or (target.exists() and target.read_bytes() != data):
            raise ValueError(f"refusing to overwrite {fixture}")
        if not target.exists():
            missing[target] = data
        for consumer in consumers:
            policy = RELEASES / f"{consumer}-infrastructure-admission-v1.json"
            admission = json.loads(policy.read_bytes())
            snapshot = RELEASES / f"{consumer}-infrastructure-source-manifest.json"
            raw = snapshot.read_bytes()
            if sha(raw) != admission["source_manifest_sha256"]:
                raise ValueError(f"unsealed snapshot for {consumer}")
            artifacts = json.loads(raw)["artifacts"]
            if [a["sha256"] for a in artifacts if a["source"] == source] != [sha(data)]:
                raise ValueError(f"{source} differs from the sealed manifest for {consumer}")
            row = {
                "consumer": consumer,
                "source_repository": "CultureBotAI/culturebotai-claw",
                "source_ref": admission["source_ref"],
                "source_path": source,
                "source_blob": blob,
                "sha256": sha(data),
                "bytes": len(data),
                "fixture": fixture,
                "snapshot": snapshot.relative_to(ROOT).as_posix(),
                "snapshot_sha256": sha(raw),
            }
            existing = [
                r for r in records if r["consumer"] == consumer and r["source_path"] == source
            ]
            if existing and existing != [row]:
                raise ValueError(f"conflicting provenance for {consumer} and {source}")
            if not existing:
                additions.append(row)
    return missing, additions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    raw = PROVENANCE.read_bytes()
    document = json.loads(raw)
    missing, additions = prepare(document["records"])
    print(json.dumps({
        "apply": args.apply,
        "fixtures": {path.relative_to(ROOT).as_posix(): sha(data) for path, data in missing.items()},
        "added_rows": len(additions),
    }, indent=2))
    if args.apply:
        if PROVENANCE.read_bytes() != raw:
            raise ValueError("provenance changed during preparation")
        for target, data in missing.items():
            with target.open("xb") as stream:
                stream.write(data)
        if additions:
            document["records"].extend(additions)
            PROVENANCE.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
