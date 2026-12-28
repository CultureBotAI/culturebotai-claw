# CultureBotAI CLAW

CultureBotAI CLAW coordinates validation, curation, and shared tooling across
the Mech repositories: CultureMech, MediaIngredientMech (MIM),
CommunityMech, TraitMech, ProteinTraitsMech, AntibioticMech,
CellStructureMech, HabitatMech, NaturalProductMech, TaxonMech,
PathwayMech, DUFMech, CMMMech, AIMech, EdgeMech, CofactorMech (admission pending), AssayMech (admission pending), RNATraitsMech, GapMech and ScaleupMech (governed files only).
`src/kg_microbe_fleet/fleet.yaml` is the
canonical definition of that fleet. It contains repository-aware plugins,
file-based coordination, curation pipelines, shared Mech utilities, and fleet
CI workflows.

You do not need every repository cloned to work here — set only the roots you
use, and `openclaw-cli config validate` will report the rest as "not
configured locally" instead of failing.

[Mech progress dashboard](https://culturebotai.github.io/culturebotai-claw/) tracks
current goals, verified six-goal cycles, and distinct PR rounds across the fleet.
See the [progress accounting and publication guide](docs/guides/MECH_PROGRESS.md)
for evidence rules, historical coverage, and automatic refresh.

Session working state belongs in a durable repository-owned location, and
committed batches should be published promptly. See the
[session-state and publication guide](docs/guides/SESSION_STATE_DURABILITY.md)
for the work-root policy, read-only risk reporting and closure requirements.

## Current support status

| Surface | Status |
|---|---|
| Repository configuration and identity checks | Supported; missing or wrong roots fail closed |
| File-based repository locks | Supported; atomic, lease-owned, and expiration-aware |
| Agent and pipeline discovery | Supported |
| Agent and pipeline execution through `openclaw-cli` | Not implemented; non-dry runs fail explicitly |
| Environment-curation dry run and reports | Supported |
| Environment-curation apply mode | Disabled until a validated atomic writer exists |
| Unified ingredient-mapping apply mode | Disabled until canonical and downstream writes are transactional |
| Shared history, QC, discussions, and knowledge-gap tools | Packaged and supported |
| Deep-research provider triage and schema-valid dry-run result capture | Packaged, offline, and supported; provider execution is not implemented |
| Historical scripts and phase reports | Retained for provenance; not part of the supported API |

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- Git
- `just` for repository recipes
- An Anthropic API key only for workflows that invoke an LLM

## Setup

```bash
git clone https://github.com/CultureBotAI/culturebotai-claw.git
cd culturebotai-claw
cp .env.example .env
# Edit the repository roots in .env.
uv sync --extra dev
uv run openclaw-cli config validate
uv run openclaw-cli status
```

The external OpenClaw runtime is not a package dependency while agent and
pipeline execution is disabled. Add a compatible runtime only when implementing
that integration.

Repository roots are security boundaries. Configuration validation requires
each path to be the exact Git worktree root with the expected GitHub `origin`.
Unset variables never fall back to the current directory.

## CLI

The orchestration CLI currently supports discovery, configuration checks, and
validated dry runs:

```bash
uv run openclaw-cli agent list
uv run openclaw-cli agent run validation_agent --dry-run
uv run openclaw-cli pipeline list
uv run openclaw-cli pipeline run ingredient_curation --dry-run
uv run openclaw-cli plugin list
uv run openclaw-cli plugin test lock_manager
```

Agent and pipeline execution without `--dry-run` intentionally exits nonzero
until the OpenClaw execution integration is implemented.

## Shared Mech tools

Inspect the complete PaCMAP adoption plan with
`uv run kg-microbe-embeddings rollout`. The shared vector-set builder preserves
separate definition and whole-record text, chemical structure, applicable protein,
graph and future feature spaces, with per-set provenance and coverage. Each Mech
chooses relevant sets. The builder creates local map assets from existing
vectors; downstream registry and website adoption remain explicit rollout
work. See [embedding sets](docs/guides/EMBEDDING_SETS.md) for validation,
projection commands and the repository-specific adoption gates.

Update local Mech checkouts with `just fleet-pull --apply`, or preview with
`just fleet-pull`. The preview is offline and compares cached upstream refs.
The updater fetches each clean current branch's existing `origin` upstream and
fast-forwards it; dirty, detached, diverged, locked, and unconfigured repositories
are reported individually. It preserves branch selection and local work.
Use `--mech traitmech` to select a repository, or `--json` for a structured report.
The Claude skill is `/fleet-pull`.

Report how much of each corpus carries a causal graph with
`uv run kg-microbe-graph coverage --all --summary`, or `--mech traitmech` for one
Mech's full JSON. Records a Mech declares do not need a graph (deprecated
records, relation carriers, concepts that are not habitats) are left out of the
denominator and counted per rule; mechanistic graphs, graphs per record, and
structural findings are reported beside the headline fraction. The Claude skill
is `/causal-graph-coverage`.

`src/` is installed as part of this project. These equivalent module and
console-script forms are available:

```bash
uv run kg-microbe-history --help
uv run kg-microbe-embeddings --help
uv run kg-microbe-research --help
uv run kg-microbe-reviews --help
uv run kg-microbe-governance --help
uv run kg-microbe-kgscan --help
uv run kg-microbe-qc --help
uv run kg-microbe-discussions --help

uv run python -m kg_microbe_history --help
uv run python -m kg_microbe_research --help
uv run python -m kg_microbe_reviews --help
uv run python -m kg_microbe_governance --help
uv run python -m kg_microbe_kgscan --help
uv run python -m kg_microbe_qc --help
uv run python -m kg_microbe_discussions --help
```

Canonical vendored-governance schemas, behavioral contracts, and fleet checks
live under `src/kg_microbe_governance/`. Subsystem-owned packaged schemas remain
beside their runtime; the deep-research authority is
`src/kg_microbe_research/schema/research.yaml`. Claw is their authoritative
source; every Mech consumes an immutable claw revision and no Mech acts as a
shared-file hub.
See [`docs/guides/VENDORED_GOVERNANCE.md`](docs/guides/VENDORED_GOVERNANCE.md).
The deep-research result contract and provider-free scaffold/validation flow are
documented in
[`docs/guides/DEEP_RESEARCH_RESULTS.md`](docs/guides/DEEP_RESEARCH_RESULTS.md).
The separately governed provider execution and non-billing canary boundary is
documented in
[`docs/guides/DEEP_RESEARCH_EXECUTION.md`](docs/guides/DEEP_RESEARCH_EXECUTION.md).

Structured record reviews share a LinkML schema, immutable timestamped YAML and
Markdown bundles, and fleet triage. Run `uv run kg-microbe-reviews fleet --all`
for JSON or add `--format markdown` or `--format tsv`. This reads local cached
`origin/main` without fetching; missing repositories and missing review coverage
remain visible. Findings close only through explicit, evidence-backed lineage,
not merely because a later report omits them. See
[`docs/guides/RECORD_REVIEWS.md`](docs/guides/RECORD_REVIEWS.md).

## Safety model

Cross-repository code must:

1. Resolve targets through `RepositorySettings`.
2. Verify the exact worktree and expected `origin` identity.
3. Acquire the target repository lock with the context-manager API.
4. Default to dry-run and require an explicit apply action.
5. Refuse unallowlisted recipes or operations.
6. Validate staged output before replacing source data.
7. Surface partial failures and preserve recoverable artifacts.

Example lock usage:

```python
from plugins.lock_manager import LockManager

with LockManager().lock("mediaingredientmech", "publish_sssom"):
    # Perform the already-approved operation.
    ...
```

The repository-path, recipe-allowlist, and lock guarantees are enforced in
code. Approval, backup, and transaction behavior remains the responsibility of
each writer until it adopts a shared write transaction.

## Development checks

These are the pull-request gates:

```bash
uvx ruff@0.16.3 check cli plugins pipelines src tests
uv run --extra dev mypy \
  cli/main.py plugins/repository_settings.py plugins/lock_manager.py \
  plugins/git_integration.py plugins/just_runner.py \
  src/kg_microbe_history src/kg_microbe_kgscan src/kg_microbe_fleet \
  src/kg_microbe_embeddings \
  src/kg_microbe_merge_queue src/kg_microbe_research src/kg_microbe_write \
  src/kg_microbe_workflows src/kg_microbe_progress \
  src/kg_microbe_consistency src/kg_microbe_patches \
  src/kg_microbe_evidence src/kg_microbe_graph \
  src/kg_microbe_corpus src/kg_microbe_curation src/kg_microbe_health src/kg_microbe_kgx \
  src/kg_microbe_links \
  src/kg_microbe_pages src/kg_microbe_site src/kg_microbe_skills \
  src/kg_microbe_source_queue src/kg_microbe_sources \
  src/kg_microbe_sssom src/kg_microbe_writers \
  src/kg_microbe_utils/owned_name_policy.py src/kg_microbe_utils/sssom_artifacts.py \
  src/kg_microbe_governance/__init__.py \
  src/kg_microbe_governance/__main__.py \
  src/kg_microbe_governance/fleet_audit.py \
  src/kg_microbe_governance/private_scaleup_audit.py \
  src/kg_microbe_governance/automatic_private_audit.py \
  src/kg_microbe_governance/automatic_private_audit_cli.py \
  src/kg_microbe_governance/automatic_fleet_component.py \
  src/kg_microbe_governance/public_repository_metadata.py \
  src/kg_microbe_governance/private_audit_coverage.py \
  src/kg_microbe_governance/cycle_release_audit.py \
  src/kg_microbe_governance/infrastructure_admission.py \
  src/kg_microbe_governance/consumer_admission.py \
  src/kg_microbe_governance/artifacts/scripts/run_shared_evidence_validator.py \
  src/kg_microbe_governance/artifacts/scripts/check_vendored_sync.py
uv run --extra dev python -m pytest -q \
  --cov=src --cov=cli.main --cov=plugins.repository_settings \
  --cov=plugins.lock_manager --cov=plugins.git_integration \
  --cov=plugins.just_runner --cov-report=term-missing --cov-fail-under=70
uv run --extra dev coverage report \
  --include=cli/main.py,plugins/repository_settings.py,plugins/lock_manager.py,plugins/git_integration.py,plugins/just_runner.py \
  --fail-under=60
```

Pytest intentionally collects only `tests/`. Root- and `scripts/`-level
`test_*.py` files are legacy executable diagnostics and are not CI tests.

## Repository map

```text
src/kg_microbe_agents/definitions/  packaged declarative agent definitions
cli/          openclaw-cli discovery and validation interface
pipelines/    orchestration workflows
plugins/      repository, lock, validation, ontology, and curation adapters
src/          packaged shared Mech utilities and canonical governance payloads
scripts/      maintenance, migration, and curation commands
tests/        maintained assertion-based test suite
docs/         current guides, proposals, reviews, and historical archive
workspace/    gitignored runtime locks, tasks, reports, and caches
```

See the [documentation index](docs/README.md) for longer guides and archived
project history.

### Merge queues

`uv run kg-microbe-merge-queue check` inspects native queue readiness and policy
across the manifest fleet and CLAW. The [merge queue guide](docs/guides/MERGE_QUEUES.md)
covers planning, reviewed application, queue admission and rollout verification.

When main requires the queue, merge an authorized PR with
`gh pr merge <number> --match-head-commit <reviewed-sha>`. GitHub validates the
combined commit; wait for the PR to report `MERGED` before cleaning up its branch.
Queue admission and auto-merge scheduling are still pending work.
