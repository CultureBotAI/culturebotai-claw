# AGENTS.md

Codex and Antigravity read this repository guide directly. Claude Code reads
it through the `CLAUDE.md` symlink. `.agents/skills` links to `.claude/skills/`.
Start at [the documentation index](docs/README.md). Code and tests take
precedence over older guidance. Never use reports in `docs/archive/` as current
operating instructions. Keep historical completion, phase and session reports there.

Never print credentials or authenticated URLs, push private inputs or logs,
or post local paths, native session IDs or terminal text publicly.
Only the approved receipt may leave a private audit.
A review alone gives no permission to push, merge, file an issue, post a
comment or send a message.

## Fact-based answers only

Verify comparisons, counts, status and historical claims with a tool in this
conversation. Recheck even your own earlier claims. Memory, typical behavior
and prior summaries are insufficient when code, issues or checkouts can change.

- Prefer a live check over memory: `gh api`/`gh pr view`/`gh issue view` over
  a remembered issue list; `git log`/`git blame` over a recalled commit; a
  fresh `Read` over trusting an earlier read of the same file.
- A downstream Mech's local checkout can lag its `origin/main` significantly;
  verify against `gh api` or a fresh `git fetch`, not the working tree on disk,
  before asserting what a Mech currently contains.
- If a claim can't be verified this session, say so ("I did not check X" /
  "I don't know") instead of presenting a plausible guess as fact.

## Purpose and boundaries

This repository owns orchestration, cross-repository safety primitives, shared
Mech utilities, fleet checks, and curation support. Do not edit a downstream
repository directly from an ad hoc path. Resolve and verify it through the
orchestration layer. `src/kg_microbe_fleet/fleet.yaml` is the canonical Mech
list; do not re-declare it in code. Read it through
`kg_microbe_fleet.load_fleet_manifest()`. Current members (the manifest wins):
CultureMech, MediaIngredientMech (canonically abbreviated MIM), CommunityMech,
TraitMech, ProteinTraitsMech (GitHub slug lowercase `proteintraitsmech`),
AntibioticMech, CellStructureMech, HabitatMech, NaturalProductMech, TaxonMech,
PathwayMech, DUFMech, CMMMech, AIMech and EdgeMech.
[CofactorMech](docs/guides/COFACTORMECH_ADMISSION.md) and
[AssayMech](docs/guides/ASSAYMECH_ADMISSION.md) have admission pending.
[RNATraitsMech](docs/guides/RNATRAITSMECH_ADMISSION.md), GapMech and ScaleupMech
are admitted for governed files only. ScaleupMech is subject to the protected
source and native installation checks.
Root variables use the full name in uppercase plus `_ROOT`, such as
`MEDIAINGREDIENTMECH_ROOT` (not `MIM_ROOT`). The manifest's `environment_variable`
is authoritative. Consult each Mech's declaration rather than assuming a capability applies
fleet-wide. Read [the fleet guide](docs/agents/fleet.md) before moving
or editing the manifest, configuring or validating roots, or changing fleet
membership, Mech schemas/corpora or published Pages sites. Keep the companion
site synchronized with those changes.

For [governed files](docs/guides/VENDORED_GOVERNANCE.md), edit Claw’s canonical
source. Never patch a Mech copy by hand. Preview pin updates with
`just governed-workflow-pins`. After committing changes to [baseline inputs](docs/guides/MECH_TEMPLATE.md),
preview the refresh with `uv run python -m kg_microbe_skills.template_cli refresh --source-root .`.
Add `--apply` to either command to write the reviewed changes.

## Supported versus experimental surfaces

Experimental or disabled paths include `openclaw-cli agent run` and
`pipeline run` without `--dry-run`, environment-curation and unified mapping
apply modes, and provider command construction and execution in `kg_microbe_research`.
Never describe a path as implemented merely because an agent definition,
configuration section or placeholder exists.
Read [surfaces and tools](docs/agents/surfaces-and-tools.md) before using,
changing or describing any surface or console script, running a root-level
or `scripts/` script, locating claw or Mech roots in code, writing skill path
references or installing a rendered skill adapter.

## Setup and checks

On the first checkout only, run `cp .env.example .env` and edit the repository roots.

Run `uv sync --extra dev` and `uv run openclaw-cli config validate`.

### Core Python checks

The [GitHub workflow](.github/workflows/tests.yaml) uses Python 3.13 and Node 22,
checks the active cron profile and workflow pins, prepares the template source,
verifies the baseline and runs Python 3.11, embedding and history tests.

```bash
uvx ruff@0.16.3 check cli plugins pipelines src tests
uv run --extra dev mypy \
  cli/main.py plugins/repository_settings.py plugins/lock_manager.py plugins/git_integration.py plugins/just_runner.py \
  src/kg_microbe_history src/kg_microbe_kgscan src/kg_microbe_fleet src/kg_microbe_embeddings \
  src/kg_microbe_merge_queue src/kg_microbe_research src/kg_microbe_write src/kg_microbe_workflows \
  src/kg_microbe_progress src/kg_microbe_consistency src/kg_microbe_patches src/kg_microbe_evidence \
  src/kg_microbe_graph src/kg_microbe_corpus src/kg_microbe_curation src/kg_microbe_health src/kg_microbe_kgx \
  src/kg_microbe_links src/kg_microbe_pages src/kg_microbe_site src/kg_microbe_skills src/kg_microbe_source_queue \
  src/kg_microbe_sources src/kg_microbe_sssom src/kg_microbe_writers src/kg_microbe_utils/owned_name_policy.py \
  src/kg_microbe_utils/sssom_artifacts.py src/kg_microbe_governance/__init__.py src/kg_microbe_governance/__main__.py \
  src/kg_microbe_governance/fleet_audit.py src/kg_microbe_governance/private_scaleup_audit.py \
  src/kg_microbe_governance/automatic_private_audit.py src/kg_microbe_governance/automatic_private_audit_cli.py \
  src/kg_microbe_governance/automatic_fleet_component.py src/kg_microbe_governance/public_repository_metadata.py \
  src/kg_microbe_governance/private_audit_coverage.py src/kg_microbe_governance/cycle_release_audit.py \
  src/kg_microbe_governance/infrastructure_admission.py src/kg_microbe_governance/consumer_admission.py \
  src/kg_microbe_governance/artifacts/scripts/run_shared_evidence_validator.py \
  src/kg_microbe_governance/artifacts/scripts/check_vendored_sync.py
uv run --extra dev python -m pytest -q --cov=src --cov=cli.main --cov=plugins.repository_settings \
  --cov=plugins.lock_manager --cov=plugins.git_integration --cov=plugins.just_runner \
  --cov-report=term-missing --cov-fail-under=70
uv run --extra dev coverage report --fail-under=60 \
  --include=cli/main.py,plugins/repository_settings.py,plugins/lock_manager.py,plugins/git_integration.py,plugins/just_runner.py
```

Pytest collects only `tests/`; a root or `scripts/` file named `test_*.py` is a
legacy executable diagnostic unless deliberately migrated into `tests/` with assertions.

## Mandatory cross-repository mutation checklist

Before any downstream write:

1. Run `openclaw-cli config validate` and resolve the target through
   `RepositorySettings`; never default a missing root to `.`.
2. Confirm the target is the exact expected worktree and GitHub `origin`.
3. Inspect branch, staged changes, unstaged changes, and untracked files.
4. Obtain user approval when the operation changes downstream data, schemas,
   Git state, or published artifacts.
5. Acquire the repository lock with `LockManager.lock(...)`.
6. Run the operation in dry-run mode first when available.
7. Stage output, validate it, then replace destination files atomically.
8. Report modified files, validation results, partial failures, and recovery path.

Use the context manager, `with LockManager().lock("culturemech", "operation_name"):`
from `plugins.lock_manager`, so exceptions cannot skip release. Do not use manual
acquire/release pairs in new code. Never force-release another lease as routine
error recovery.

## Research provider safety

A live research call may consume a quota or incur a charge. It must satisfy the
three independent policy conditions (live execution, usage authorization, plan
agreement) in [`docs/agents/research-provider-safety.md`](docs/agents/research-provider-safety.md);
read it before making any live provider call, or running, changing or testing
`kg_microbe_research`, its CLI and exit codes, or a Mech execution-contract
runner (which must still consult the policy gate before any live provider call).
Never call a provider to test this code. Never put credential values in an
evidence file. Never deserialize a saved `ResearchPlan` into execution authority.

## Durable session state and publication

Use the gitignored `<repo>/.temp/` for new session worktrees, campaigns, batch
state, review drafts and handoffs; use `~/agent-work/<repo>/` for a separate
clone. Verify the ignore rule before use. Never store session state or helper scripts in `/tmp`,
`/private/tmp` or `$TMPDIR`. Disposable caches and pytest temporary fixtures may
use system temp roots. Retain maintained helper scripts and final evidence in
their native tracked directories; ignored state is not a backup or publication.

Push each authorized committed batch branch to `origin` the same day, even
without a PR. Verify its exact remote head, and report a failed push as a blocker.
Check current workflow triggers before claiming that branch pushes run no CI.
A goal delivering commits cannot close while recorded commits exist only locally.
No force push, merge, cleanup or additional authorization follows from this rule.
See [durable session state](docs/guides/SESSION_STATE_DURABILITY.md).

Existing CLAW service runtimes stay at their configured durable roots under
`OPENCLAW_WORKSPACE`; moving a live runtime is a separately reviewed operation.
Do not rewrite active session bindings or ledgers merely to adopt this convention.

## Configuration rules

- Start from `.env.example`; do not commit `.env` or credentials.
- Repository paths must be explicit, absolute for automation, and free of
  unresolved `${...}` expressions.
- Repository-aware plugins must consume `RepositorySettings`, not call
  `os.getenv` independently.
- Command/recipe allowlists deny by default.
- Runtime artifacts belong under `OPENCLAW_WORKSPACE` (default `./workspace`).
- The path, identity, allowlist, and lock controls are enforced. Do not claim
  that approval, backups, or transactional writes are centrally enforced for a
  writer unless its code and tests demonstrate that behavior.

## Change conventions

- Add regression tests under `tests/` for every repaired failure mode.
- **A test for a distinction must be driven by an input where the two sides
  differ, and mutation is how you find out.** Revert the fix and confirm the
  test goes red (#286). Run each mutation check in a fresh Python process running
  pytest; a child interpreter does not inherit `tests/conftest.py`'s import hook,
  so there use a fresh `PYTHONPYCACHEPREFIX` (`-B` alone still reads existing caches).
  Read [`docs/agents/testing.md`](docs/agents/testing.md) before writing or changing a test.
- Return nonzero from CLI failures; printing an error is not sufficient.
- Do not swallow partial failures into a successful report.
- Use timezone-aware UTC timestamps.
- Serialize a downstream record with `kg_microbe_write.dump_record(mech_key, …)`,
  never a local `yaml.safe_dump`. Where a Mech's manifest `serialization` profile
  says `verified: false`, the call refuses: write only through that Mech's own
  documented path, or, if it has none, do not write and file or route an issue.
  Read [`docs/agents/downstream-writes.md`](docs/agents/downstream-writes.md) before
  adding or changing any downstream record.
- Use atomic creation/replacement for locks and curated data. For a writer that
  touches more than one file, prefer `ValidatedWriteTransaction` over a
  per-record write loop, which can leave an unknown subset of the corpus modified.
- Preserve unrelated user changes and generated artifacts.
- Prefer `uv run python` over machine-specific interpreter paths.
- Keep README user-facing; put agent-only constraints here (task-specific ones in
  `docs/agents/`); put detailed design rationale in `docs/proposals/` or `docs/guides/`.

## Prompts, reviews and goal sessions

The live claw monitor checkout is a deployment, never an automatic freshness
pull target. Use an owned isolated default base for claw tasks. Keep the private
native identities and free-text session content out of public JSON. Read
[`docs/agents/goals-and-reviews.md`](docs/agents/goals-and-reviews.md) before
running boss or autonomous loops; starting, closing or handing over an agy or
Codex goal; opening any PR in a goal, or reporting or changing progress
counters, publication or the `mech-progress-data` branch; handling monitoring
requests or live control code; reviewing PRs, issues, Mech HTML or repository
clutter; or running or changing `/curate`, `/goal` prompts, project commands,
or review workflows in `.claude/workflows/`.
