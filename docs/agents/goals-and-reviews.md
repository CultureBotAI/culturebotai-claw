# Prompts, reviews, goal sessions and progress accounting

Adapted from `AGENTS.md`, which says when to read it. Code-span paths
are relative to the repository root; links are relative to this file.

## Prompts and review workflow

- [Boss](../../.claude/skills/boss/SKILL.md) and [autonomous loops](../AUTONOMOUS_LOOPS.md) follow the [XMechBay fleet control contract](https://github.com/CultureBotAI/XMechBay/blob/main/docs/fleet-control-contract.md) for ownership, session naming and input boundaries.
- [Mech HTML review](../../.claude/skills/mech-html-review/SKILL.md) audits published
  Mech interfaces against the current DisMech UI and the X-Mech Website features
  matrix, saving timestamped reports without changing sites or repositories.
- [Mech HTML design](../../.claude/skills/mech-html-design/SKILL.md) compares applicable
  data-display, navigation and interaction patterns across current Mech sites,
  and guides source-level fixes with rendered desktop, mobile and keyboard checks.
- [Fleet repository cleanup](../../.claude/skills/fleet-repo-crud-cleanup/SKILL.md)
  inventories ignored/untracked clutter across current Mechs, preserves research
  and recovery state, and separates review from authorized file/Git actions.
- [Fleet activity status](../../.claude/skills/fleet-activity-status/SKILL.md) tables what
  was opened, merged and closed in the last week, with CI and merge times.
- [Fleet issue status](../../.claude/skills/fleet-issue-status/SKILL.md) inventories
  Claw and the manifest's Mechs in descending open-issue-count order, with
  Markdown, TSV, and JSON review columns. It is the common intake for issue
  reviews; unreviewed rows are not automatically prioritized or closed.
- [Fleet issue review](../../.claude/skills/fleet-issue-review/SKILL.md) reviews the
  published manifest's Mech issue queues, prioritizes shared themes, and plans
  parallel work around dependencies and ownership.
- [Review open issues](../../.claude/skills/review-open-issues/SKILL.md) triages claw's
  complete issue queue against the current default branch. Reviews report locally;
  explicitly requested follow-up actions retain their existing authorization.
- `src/kg_microbe_governance/artifacts/prompts/backlog-loop-goal.md` is the
  canonical hand-over prompt for the native `/goal` and the source vendored to
  each Mech.
  Do not recreate a project command named `/goal`.
- Use [Fleet PR review](../../.claude/skills/fleet-pr-review/SKILL.md) to review
  open pull requests across Claw and the Mechs. Report locally unless explicitly
  asked to post. Leave the branches under review unchanged.
- `.claude/workflows/dynamic-review.js` is the version-controlled source for
  `/dynamic-review`. It reports to the session by default and posts PR comments
  only when explicitly requested, and never for an incomplete review. Run it by
  name, or by `scriptPath` to this file, rather than writing a review workflow
  inline: per-review specifics go in `context`, already-filed findings in
  `exclude`. A stage whose agent returns nothing marks the run `degraded`, and
  its findings are `unverified`, never confirmed (#529).
- `tests/test_claude_workflows.py` checks every `.claude/workflows/*.js` offline,
  through `tests/workflow_harness.mjs`: stubbed agents, no model calls. It needs
  Node; locally it skips without it, in CI it fails.
- `.claude/commands/curate.md` coordinates the curation stages and must stop for
  confirmation before downstream mutations.

## Repository freshness at goal boundaries

After explicit boundary adoption, new agy and Codex goals must pass the packaged
repository-freshness gate **before** inventory or evidence freeze, including
no-change goals. Actual merges require a second gate before closure/next goal:
fetch the canonical default branch, inspect divergence and ownership, safely
fast-forward an eligible default checkout, and verify HEAD against the observed
revision plus actual merge ancestry. Consume immutable gate artifacts; do not
replace active goal evidence when a later revision appears. A candidate PR is
not release, installation or adoption. Already-running unadopted goals retain
their existing contract. See `docs/guides/REPOSITORY_FRESHNESS.md` and the separate
adoption guide for executable batch requests and approval boundaries.

The live claw monitor checkout is a deployment, never an automatic freshness
pull target. Use an owned isolated default base for claw tasks. Updating live
control code requires reviewed deployment, pin, restart and heartbeat checks.

## Mech progress accounting

For "start monitoring", "stop monitoring", or monitoring status requests, use
[Mech monitoring controls](../../.claude/skills/mech-monitor-control/SKILL.md).
`scripts/mech_monitor_control.py` manages the two configured monitoring services;
it does not launch/quit agy sessions or reset session progress. Setup and failure
handling are documented in [monitor lifecycle](../guides/MECH_MONITOR_CONTROL.md).

The progress model and public Pages projection live in `kg_microbe_progress`.
Read `docs/guides/MECH_PROGRESS.md` before changing counters or publication.
Register every goal PR, including follow-ups, using the exact supervisor session
context. A PR merge is not a verified goal closure, and a commit is not a PR
round. Never infer earlier stage completions from the current stage number.
Keep the private native identities and free-text session content out of public
JSON; use the strict public model and bundle validation. The dedicated
`mech-progress-data` branch is durable data, not a disposable feature branch.
