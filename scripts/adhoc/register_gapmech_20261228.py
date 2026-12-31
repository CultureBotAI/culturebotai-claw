"""CLAW #1507, 2026-12-28. From the preparation entry and inspected GapMech
main, generate the canonical source files for governed-only admission. Run at
CLAW 67d4794 before sealing. Does not install downstream files or change data.
"""
import json
from pathlib import Path
import yaml

gov = Path("src/kg_microbe_governance")
path = gov / "candidates.json"
candidates = json.loads(path.read_text())
row = candidates["candidates"].pop("gapmech")
assert row["repository_id"] == 1489201796 and row["github"] == "CultureBotAI/GapMech"
reasons = {
    "id_label_validation": "Verify ontology label checks against a native question with term bindings.",
    "curation_history": "Confirm the native event format with the fleet history reader on the first curated question.",
    "record_review": "Establish a review profile for questions and test it on a proposed question before enabling reviews.",
    "strict_validation": "Native QC runs closed schema validation. Verify the coordinated command with populated examples.",
    "schema_sync": "Confirm the shared schema pins and exercise an isolated synchronization before enabling writes.",
    "kgx_export": "Compare the native graph output against the shared export contract on a populated registry.",
    "sssom_export": "Verify native mapping predicates and metadata with the fleet export checker.",
    "release_management": "A public documentation site exists. Distribution of data needs a reviewed release plan.",
    "build_coordination": "The native build uses uv and just. Exercise the fleet build adapter in isolation.",
    "documentation": "Verify a coordinated documentation build before enabling this shared capability.",
    "testing": "Native QC runs the tests. Verify the fleet test adapter separately.",
    "refactoring": "Review the native package layout and command scope before coordinated refactoring.",
    "deep_research": "Define a provider profile and evidence policy for open questions before enabling research.",
    "edison_key_discovery": "No native provider workflow requires credential discovery.",
    "knowledge_gap_scan": "The registry curates questions. Decide how to prevent duplicate ingestion of gaps from other projects.",
    "source_catalogue": "Define a source acquisition and reuse policy for question evidence.",
    "evidence_reference_validation": "The repository checks citations natively. A shared validation profile needs cache and field coverage tests.",
    "taxon_links": "Assess organism context after the first question with a taxon binding.",
    "causal_graph_coverage": "Define when an open question needs a mechanism and what evidence would support its edges.",
    "page_budgets": "Establish a size baseline after populated records and search assets are published.",
    "source_queue": "A source intake queue needs an agreed question triage process.",
    "corpus_statistics": "The site reports an empty registry. Verify shared statistics with a populated record.",
    "coordination_hooks": "Review hook installation and ownership in a separate change.",
    "metpo_proposal": "A question does not establish a microbial phenotype. Review any phenotype proposal workflow separately.",
    "writer_audit": "Qualify native question writers and their round trips with the shared audit.",
    "site_contract": "The native registry and status tree are live. Verify the shared HTML contract after population.",
}
caps = row["capabilities"]
assert set(caps) == set(reasons) | {"environment_coverage", "unmapped_inventory_input", "vendored_sync"}
for key, reason in reasons.items():
    caps[key] = {"status": "disabled", "reason": reason}
caps["vendored_sync"] = {"status": "enabled"}
entry = {k: row[k] for k in ("display_name", "github", "environment_variable", "package_path", "schema_paths")}
entry.update(record_globs=["data/knowledge_gaps/**/*.yaml"], vendored_role="consumer",
             serialization={"verified": False, "reason": "Check native question round trips before enabling shared serialization."},
             capabilities=caps)
manifest = json.loads((gov / "vendored_artifacts.json").read_text())
manifest["consumers"]["gapmech"] = {k: row[k] for k in ("github", "package_path")}
for artifact in manifest["artifacts"]:
    if artifact["id"] in {"curation_timestamp_contract", "record_review_contract", "skill_frontmatter_contract"}:
        artifact["consumers"].append("gapmech")
queue = Path("src/kg_microbe_merge_queue/policy.json")
policy = json.loads(queue.read_text())
policy["gapmech"] = {".github/workflows/qc.yaml": ["qc"], ".github/workflows/vendored-sync.yaml": ["vendored-sync"]}
for dest, doc in ((path, candidates), (gov / "vendored_artifacts.json", manifest), (queue, policy)):
    dest.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
with Path("src/kg_microbe_fleet/fleet.yaml").open("a") as f:
    block = yaml.safe_dump({"gapmech": entry}, sort_keys=False, width=10000, allow_unicode=True)
    f.write("\n" + "".join("  " + line + "\n" for line in block.splitlines()))
