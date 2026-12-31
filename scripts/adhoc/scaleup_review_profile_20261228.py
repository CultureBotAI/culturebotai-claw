"""CLAW #1254, Dec 28 2026. Derive the public profile fingerprint from
the reviewed canonical revision. Print only, without publishing a source.
"""
import json
import subprocess
from pathlib import Path

from kg_microbe_governance import scaleup_transition as transition
from kg_microbe_governance.artifacts.scripts.check_vendored_sync import parse_manifest
from kg_microbe_governance.infrastructure_admission import NATIVE_TESTS

ROOT = Path(__file__).resolve().parents[2]
BASE = "67d47940aa9e94e5dd783f8e514b6628bdfcc0cd"
PATH = "src/kg_microbe_governance/vendored_artifacts.json"
raw = subprocess.check_output(["git", "--no-replace-objects", "show", BASE + ":" + PATH], cwd=ROOT)
data = json.loads(raw)
assert transition.KEY not in data["consumers"]
data["consumers"][transition.KEY] = {"github": "CultureBotAI/ScaleupMech", "package_path": "src/scaleupmech"}
for row in data["artifacts"]:
    if row["id"] in NATIVE_TESTS:
        row["consumers"].append(transition.KEY)
model = parse_manifest(json.dumps(data).encode())
assert len(model.artifacts_for(model.consumer_for(transition.KEY))) == 22
print(transition.profile(model))
