# CofactorMech admission and release hold

## Current assessment · 2027-01-02

[CofactorMech#87](https://github.com/CultureBotAI/CofactorMech/issues/87) compares
[CofactorMech main](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/justfile#L6-L48)
with [claw main](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_fleet/fleet.yaml#L2895-L3003).
The empty checkout describes admission only. Suggested current wording for the
next declaration follows.

> CofactorMech validates populated cofactor records, graphs and history, checks
> seed evidence, tests structured reviews and builds a checked catalogue in
> `build/site`. Shared adapters need separate verification. Only vendored
> synchronization is enabled.

The [admission verifier](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_governance/consumer_admission.py#L180-L209)
binds the original entry by digest. Preserve that entry and its evidence.
A successor needs a reviewed transition. No capability change is proposed here.

### What runs today

The [strict job](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/.github/workflows/validate-strict.yaml#L1-L37)
runs on pull requests, pushes and merge groups. It checks the review event
base, runs [`just check`](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/justfile#L6-L40)
(lint, validate, audit-seed and test), then checks vendored files. The test
recipe prepares review sources before running `uv run --locked pytest -q`.

The [Pages workflow](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/.github/workflows/pages.yaml#L38-L74)
builds the catalogue, runs `cofactormech.site --check` and tests the site.
Both the review artifact and the conditional Pages upload use **`build/site`**.
Deployment requires `PAGES_DEPLOYMENT_ENABLED=true` on main and a push or a
manual dispatch requesting deployment. A build alone proves no deployment.

### Native evidence and remaining work

| Contract | Native evidence at the linked revision | Shared check and next step |
| --- | --- | --- |
| Strict validation | The [LinkML root](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/src/cofactormech/schema/cofactormech.yaml#L73-L119) and [validator](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/src/cofactormech/validate.py#L164-L278) accepted 125 records. [Negative tests](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/tests/test_native.py#L131-L244) reject dangling graph edges, extra fields and wrong history targets. [Seed tests](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/tests/test_seed_evidence.py#L24-L63) reject a wrong target and missing locator. | [Validation agent](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_agents/definitions/dev_workflow/validation_agent.yaml#L15-L44) names `validate-schema`, `validate-data` and `validate-all`. The last two alias `validate`. Verify the shared runner fails on bad input and retains the separate seed audit. |
| Schema sync and tests | Native validation generates closed validators. The test recipe needs review sources. | [Schema sync](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_agents/definitions/dev_workflow/schema_sync_agent.yaml#L94-L114) expects a generation path such as `gen-python`. Define that step and its reproducibility check. Verify the [test adapter](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_agents/definitions/code_development/test_agent.yaml#L13-L46) prepares sources and preserves the event base. |
| History and review | [Append-only tests](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/tests/test_native.py#L261-L303) protect earlier entries. The [review contract](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/tests/test_record_review_contract.py#L22-L101) checks saved bundles and the [event test](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/tests/test_review_event_base.py#L71-L92) rejects deletion. | Exercise the [shared skill routes](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_skills/skills.yaml#L319-L466) with the native writer and rubric. Verify saved reviews against their source revisions. Keep shared serialization off pending a byte round trip. |
| Census and graph coverage | All 125 records have IDs, names, history and evidence. 119 carry 120 graphs. The [authoring stage](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/workflow/mech-workflow.yaml#L35-L44) remains blocked. | Declare census fields and test the [coverage mapping](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_graph/coverage.py#L256-L335) for `causal_graphs`, node IDs and kinds, and edge subjects, relations and objects. Agree on applicability before interpreting missing graphs. |
| HTML and budgets | The [native checker](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/tests/test_site.py#L214-L225) and [shared check](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_site/contract.py#L437-L474) passed 127 pages. Both rejected an added link to `records/missing/index.html` in a disposable build. | Test `site_path` and `published_root` as `build/site` with prefix `/CofactorMech/` in clean CI. The build measured 268 files and 3,224,860 bytes. Supply a reviewed [budget file](https://github.com/CultureBotAI/culturebotai-claw/blob/55d38e4983f0cc209882bd3c5ff095d32916f1de/src/kg_microbe_pages/budgets.py#L166-L207) and test an overrun. |
| Vendored sync | All 22 governed payloads match the [native pin](https://github.com/CultureBotAI/CofactorMech/blob/2df3394f492433d62cd2f2e2bb89b2706dd61759/scripts/.vendored_canon_ref). | Continue checking the pinned release. Differences from a later claw tree do not imply drift from that pin. |

## Historical admission record

CofactorMech is a public cofactor corpus at
[CultureBotAI/CofactorMech](https://github.com/CultureBotAI/CofactorMech).
This admission reserves its integration identity and planned paths. The inspected
main is the empty initial commit
`3cb9d7a6ce527c84277daf6ddfd5cd56decbb4d1`, verified on 2026-11-08.
The scaffold and evidence-backed seed records are separate downstream PRs;
registration does not claim they have merged.

The package is `src/cofactormech`, the planned LinkML root is
`src/cofactormech/schema/cofactormech.yaml`, and the record inventory is
`data/cofactors/*.yaml`. Configure `COFACTORMECH_ROOT` to an identity-verified
worktree, for example `~/agent-work/CofactorMech/repo`. Keep clones, worktrees,
review receipts, unpublished commits and retained session state under
`~/agent-work/CofactorMech/`; never retain them in temporary system directories.
Push authorized committed work the same day.

## Capability and artifact status

No implementation capability is enabled based on a scaffold branch. The
manifest requires every authoritative consumer to enable `vendored_sync` as a
governance obligation; the exact 22 missing artifacts are recorded in
`tests/test_vendored_consumer_completeness.py`. That admission ledger is not proof
of deployment. It rejects an additional gap and also fails once the scaffold
reaches main, requiring removal of the completed exception.

The workflow/check mapping is the planned unconditional
`.github/workflows/validate-strict.yaml` / `validate-strict` contract. It does
not enable a remote ruleset or demonstrate a queue merge. The scaffold must
provide the actual check and `merge_group` trigger before queue activation.
Native validation, schema generation, history, source catalogues, scientific
cross-links and serialization each require their own adoption evidence before
shared capabilities are enabled. The embeddings row is a deferred text plan,
with the inspected empty tree as evidence and no claimed vectors or projection.

## Bootstrap provenance

The governance synchronizer cannot select a repository absent from its pinned
manifest. A pushed immutable commit of this admission branch can supply the
new consumer identity for supported dry-run and apply synchronization, using
the package at that exact same commit. The scaffold records that full SHA in
`scripts/.vendored_canon_ref`; all payloads remain canonical and unmodified.
An unmerged published commit is a bootstrap source, not an approved fleet
release. Preserve the pin's commit until a later reviewed re-pin is complete.

## Separate admission proposal and release hold

Protected main merged EdgeMech admission PR #953 while CofactorMech was being
reviewed. Its exact fifteen-member cohort correctly rejected this sixteenth
registration (issue #1061). This PR therefore proposes a separate immutable
Cofactor infrastructure admission. It does not extend EdgeMech's exception or
retire the active single-DUF cycle release.

`releases/cofactormech-infrastructure-admission-v1.json` binds Cofactor's exact
identity and conservative fleet entry, empty main above, and published source
pin `5790569efd881bd8bca82a04ea278cc462c0c2c8`. The corresponding source manifest
is retained verbatim. Cofactor owes all 22 applicable universal artifacts,
including all three native contracts that EdgeMech deliberately excludes.
Existing DUF/Edge declarations and source snapshots remain byte-identical;
historical consumers retain their original permitted pins and EdgeMech retains
only its separately approved source pin.

The candidate validator proves the complete cohort equals the historical fleet
plus individually declared additions before projecting the legacy Edge view.
It rejects unknown members, altered prior identities or applicability, native
test omissions and unbound source metadata. At runtime, each new declaration
must have one immutable introduction on protected main's first-parent history
after the original lane. Editing, deleting or resurrecting it is refused.
Unmerged candidate declarations cannot activate against the protected PR base.

Protected code selects each exact data ref. It reads committed Git bytes even
when index flags hide a working-file edit, authenticates source objects before
binding their data URLs, and never executes code from a downstream pin. The
Cofactor sync route accepts only its exact declared identity/ref pair and fetches
its frozen payload bytes; later current payloads cannot be served under that
old ref. Normal canonical synchronization still requires package/ref equality.

The exact empty bootstrap may report pending infrastructure with zero artifacts
checked and `installation_verified: false`. Any change to main expires this
state; partial installation or an unknown pin fails. The temporary completeness
ledger cannot waive a different empty tip. Once the scaffold reaches main,
remove its completed ledger entry and verify the actual committed artifacts.

**This remains a draft proposal and is not merge-ready until independent review,
re-review and all checks pass, followed by the user's explicit merge decision.**
A green PR audits the protected base's deployed cohort, not an already deployed
Cofactor admission. Only a user-approved protected merge can activate the new
infrastructure declaration. It enables no scientific capability or worker.

The normal coordinated shared-pin release remains a separate procedure: inspect
all committed consumer tips, account for coupled pins, synchronize an approved
canonical revision and pass the complete fleet audit. Existing consumers are
outside this PR's mutation scope. Remote merge-queue activation and the X-Mech
Suite projection are deferred to separately reviewed release work. Later Mechs
need their own declarations and reviews; this proposal authorizes only Cofactor.

Cofactor seeds are candidates derived from MIM roles, not automatic assertions
of cofactor identity or biochemical requirement. Record evidence separately for
coenzymes, prosthetic groups and metal ions. Use only verified MIM, PathwayMech
and ProteinTraitsMech targets with immutable source revisions. Until MIM #1265
is merged, supplier links are provisional; no guessed `MIM:` identifier is
permitted. Missing evidence remains an explicit curation gap.
