#!/usr/bin/env python3
"""Move RNATraitsMech from claw's candidate list to a fleet member entry (step 1 of 2).

Purpose: write the registration that claw #1520 asks for: the fleet entry, the governed
  consumer, the runtime and research lists, the merge queue policy and the embedding plan.
  The sealed declaration (step 2) is written later by claw's own
  scripts/adhoc/seal_rnatraitsmech_admission_20261227.py, because it names this commit.
Inputs: argv[1], a clean claw worktree whose candidates.json still lists rnatraitsmech.
Outputs: edits to that worktree. Every replacement must match exactly once, or it stops.
Serves: CultureBotAI/culturebotai-claw #1512 and #1520. Date: 2026-12-27.
"""
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(sys.argv[1]).resolve()
KEY = "rnatraitsmech"
AUDITED = "c9b91837b307c76cb6e22220a06693a323aad612"
NATIVE_TESTS = {"curation_timestamp_contract", "record_review_contract", "skill_frontmatter_contract"}

# Reasons that differ from the candidate entry. The sealed declaration fixes this wording, so each
# one names the check to do, no file paths (tests/test_manifest_reason_claims.py) and no bare issue numbers.
UPDATED = {
    "curation_history": "Curators append record events and write separate session files. Verify both with the "
                        "fleet history checks before enabling them.",
    "record_review": "The repository has a native review profile and the shared review tools. Run one bounded "
                     "fleet review first, and confirm that a person still decides REVIEWED status.",
    "strict_validation": "The native validator adds axis, evidence and review rules to a closed record schema. "
                         "Test the fleet command against both before enabling it.",
    "release_management": "Settle source rights and release metadata (RNATraitsMech issue 4) before distribution.",
    "documentation": "Local QC builds the MkDocs guides. Verify one coordinated documentation change before "
                     "enabling this. Public Pages deployment is a separate decision.",
    "knowledge_gap_scan": "The fleet scan labels every proposal KNOWLEDGE_GAP. Curators should first decide "
                          "whether OPEN_QUESTION fits better, then add a scan configuration.",
    "source_catalogue": "The native queue ranks leads. A catalogue also needs redistribution rights and asset "
                        "checks (RNATraitsMech issue 4).",
    "evidence_reference_validation": "Native validation checks quotes against a reference cache that Git ignores. "
                                     "A fleet profile needs a cache the fleet reader accepts, and must cover "
                                     "definitions, records, descriptors, mappings, mechanism nodes and causal edges.",
    "taxon_links": "Trait definitions are reusable across organisms. Reassess taxon fields when the occurrence "
                   "model (RNATraitsMech issue 2) is defined.",
    "page_budgets": "Measure the published browser and schema pages before setting size limits for the site.",
    "source_queue": "At admission the native queue lacked nine of the fleet contract's eleven core columns, "
                    "including source_id. Migrate it, and record verified terms and dates for adopted sources, "
                    "before enabling the reader.",
    "sssom_export": "Validate one evidenced mapping through the native SSSOM writer and the fleet reader before "
                    "activation.",
    "site_contract": "The repository checks its site with its own settings. Review the built browser and guides "
                     "against the fleet site contract before enabling this.",
}


def once(path, old, new):
    file = ROOT / path
    text = file.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{path}: expected one match, found {text.count(old)}: {old[:70]!r}")
    file.write_text(text.replace(old, new))


def append(path, addition):
    file = ROOT / path
    file.write_text(file.read_text().rstrip("\n") + "\n" + addition)


# Candidate entry -> fleet entry.
path = ROOT / "src/kg_microbe_governance/candidates.json"
raw = path.read_text()
document = json.loads(raw)
indent = 2
assert json.dumps(document, indent=indent, ensure_ascii=False) + "\n" == raw, "candidates.json has another layout"
candidate = document["candidates"].pop(KEY)
path.write_text(json.dumps(document, indent=indent, ensure_ascii=False) + "\n")

capabilities = {}
for name, value in candidate["capabilities"].items():
    if name == "vendored_sync":
        capabilities[name] = {"status": "enabled"}
    else:
        capabilities[name] = {"status": value["status"], "reason": UPDATED.get(name, value["reason"])}
entry = {
    "display_name": candidate["display_name"],
    "github": candidate["github"],
    "environment_variable": candidate["environment_variable"],
    "package_path": candidate["package_path"],
    "schema_paths": candidate["schema_paths"],
    "record_globs": candidate["record_globs"],
    "vendored_role": "consumer",
    "serialization": {
        "verified": False,
        "reason": "The native writers keep their own YAML layout. Measure record round trips "
                  "before enabling shared serialization.",
    },
    "capabilities": capabilities,
}
body = yaml.safe_dump({KEY: entry}, sort_keys=False, allow_unicode=True, width=10**6)
body = "".join("  " + line + "\n" for line in body.splitlines())
append("src/kg_microbe_fleet/fleet.yaml",
       "\n  # Admission commits RNATraitsMech to the governed files only. Every other\n"
       "  # capability stays off until its native check has been verified.\n" + body)

# Governed consumer: all universal files, including the three native tests.
path = ROOT / "src/kg_microbe_governance/vendored_artifacts.json"
raw = path.read_text()
manifest = json.loads(raw)
assert json.dumps(manifest, indent=2, ensure_ascii=False) + "\n" == raw, "vendored_artifacts.json has another layout"
manifest["consumers"][KEY] = {"github": candidate["github"], "package_path": candidate["package_path"]}
changed = 0
for artifact in manifest["artifacts"]:
    if artifact["id"] in NATIVE_TESTS:
        artifact["consumers"].append(KEY)
        changed += 1
assert changed == 3
path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

path = ROOT / "src/kg_microbe_merge_queue/policy.json"
raw = path.read_text()
policy = json.loads(raw)
assert json.dumps(policy, indent=2, ensure_ascii=False) + "\n" == raw, "policy.json has another layout"
policy[KEY] = {".github/workflows/qc.yaml": ["qc"], ".github/workflows/vendored-sync.yaml": ["vendored-sync"]}
path.write_text(json.dumps(policy, indent=2, ensure_ascii=False) + "\n")

append(".env.example", "RNATRAITSMECH_ROOT=/absolute/path/to/RNATraitsMech\n")
once("src/kg_microbe_config/openclaw_config.yaml",
     '    description: "Microbial characterization and CMM assays with sourced method and measurement scope"\n',
     '    description: "Microbial characterization and CMM assays with sourced method and measurement scope"\n\n'
     "  rnatraitsmech:\n    path: ${RNATRAITSMECH_ROOT}\n    type: python\n    package_manager: uv\n"
     '    task_runner: just\n    description: "Evidence-backed classes of RNA sequence, structure and function traits"\n')
append("src/kg_microbe_embeddings/rollout.yaml", f"""  {KEY}:
    revision: {AUDITED}
    native: no_pipeline_in_audited_source
    evidence:
    - src/rnatraitsmech/schema/rnatraitsmech.yaml
    - src/rnatraitsmech/site.py
    - data/traits/rna_tetraloop.yaml
    sets:
      record-text:
        modality: text
        representation: whole_record
        entity_type: rna_trait_class
        state: planned
        notes: Four proposed trait classes exist at this revision, too few for a useful map. No encoder, vectors or projection exist.
    actions:
    - Count reviewed trait classes before designing a versioned text recipe. Keep a trait class distinct from any observed RNA molecule.
    tracking:
    - https://github.com/CultureBotAI/culturebotai-claw/issues/426
""")
once("src/kg_microbe_fleet/schema/fleet_pull.yaml", "        description: AssayMech repository.\n",
     "        description: AssayMech repository.\n      rnatraitsmech:\n        description: RNATraitsMech repository.\n")
once("src/kg_microbe_research/schema/research.yaml", "      AssayMech:\n", "      AssayMech:\n      RNATraitsMech:\n")

once("AGENTS.md", "- AssayMech (`ASSAYMECH_ROOT`) — admission pending; see the admission guide\n",
     "- AssayMech (`ASSAYMECH_ROOT`) — admission pending; see the admission guide\n"
     "- RNATraitsMech (`RNATRAITSMECH_ROOT`) — governed files only; see the admission guide\n")
once("README.md", "CofactorMech (admission pending), and AssayMech (admission pending).",
     "CofactorMech (admission pending), AssayMech (admission pending), and RNATraitsMech.")
append("docs/README.md", "- [RNATraitsMech admission](guides/RNATRAITSMECH_ADMISSION.md): "
       "what admission covers, the order of steps and what stays off.\n")

# Tests that list the members.
once("tests/test_fleet_count_prose.py", "assert len(load_fleet_manifest().mechs) == 17",
     "assert len(load_fleet_manifest().mechs) == 18")
once("tests/test_fleet_manifest.py", '    "assaymech",\n)', '    "assaymech",\n    "rnatraitsmech",\n)')
once("tests/test_fleet_manifest_profiles.py", '        ("data/assays/*.yaml",),\n    ),\n',
     '        ("data/assays/*.yaml",),\n    ),\n    "rnatraitsmech": (\n        "src/rnatraitsmech",\n'
     '        ("src/rnatraitsmech/schema/rnatraitsmech.yaml",),\n        ("data/traits/**/*.yaml",),\n    ),\n')
once("tests/test_agent_fleet_scope.py",
     '        # EdgeMech, CofactorMech, and AssayMech have no verified generic agent adapters.\n'
     '        excluded |= {"edgemech", "cofactormech", "assaymech"}\n',
     '        # These members have no verified generic agent adapters.\n'
     '        excluded |= {"edgemech", "cofactormech", "assaymech", "rnatraitsmech"}\n')
once("tests/test_skill_catalogue.py", 'set(manifest.mechs) - {"edgemech", "cofactormech", "assaymech"}',
     'set(manifest.mechs) - {"edgemech", "cofactormech", "assaymech", "rnatraitsmech"}')
once("tests/test_skill_catalogue.py", 'for key in ("edgemech", "cofactormech", "assaymech"):',
     'for key in ("edgemech", "cofactormech", "assaymech", "rnatraitsmech"):')
once("tests/test_vendored_consumer_completeness.py",
     '@pytest.mark.parametrize("consumer", ["cofactormech", "assaymech"])',
     '@pytest.mark.parametrize("consumer", ["cofactormech", "assaymech", "rnatraitsmech"])')
once("tests/test_review_domain_fit.py", '    "edgemech": ("provenance", "source-occurrence"',
     '    "rnatraitsmech": ("scope", "rna-trait-class", "Synthetic RNA loop class", "trait", '
     '"Class definition distinguished from a fold observed in one molecule"),\n'
     '    "edgemech": ("provenance", "source-occurrence"')

# The candidate tests that named RNATraitsMech move to tests/test_rnatraitsmech_admission.py.
once("tests/test_preparation_candidates.py", '["stressresponsemech", "gapmech", "rnatraitsmech"]',
     '["stressresponsemech", "gapmech"]')
once("tests/test_preparation_candidates.py", '@pytest.mark.parametrize("name", ["GapMech", "RNATraitsMech"])',
     '@pytest.mark.parametrize("name", ["GapMech", "StressResponseMech"])')
path = ROOT / "tests/test_preparation_candidates.py"
text = path.read_text()
start = text.index("def test_rnatraitsmech_resolves_its_own_repository_and_native_trait_records")
end = text.index("def test_candidate_target_revalidates_actual_origin_and_never_defaults_path")
path.write_text(text[:start] + text[end:])

# The candidate guide's RNATraitsMech section moves to the admission guide.
path = ROOT / "docs/guides/PREPARATION_CANDIDATES.md"
text = path.read_text()
start = text.index("RNATraitsMech curates evidence-backed classes of RNA traits.")
path.write_text(text[:start]
                + "RNATraitsMech was prepared here and has moved to the fleet. Its\n"
                  "[admission guide](RNATRAITSMECH_ADMISSION.md) keeps the record.\n")
print("registration written; candidate left:", sorted(document["candidates"]))
