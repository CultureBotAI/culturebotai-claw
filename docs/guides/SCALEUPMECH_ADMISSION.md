# ScaleupMech admission after scaffold adoption

The November 15, 2026 review recorded the scaffold and proposed admission in
[`candidate.yaml`](../reviews/2026-11-15-scaleup-admission/candidate.yaml) and
[`evidence.json`](../reviews/2026-11-15-scaleup-admission/evidence.json).
The candidate is review evidence. The remaining admission work from retired
proposals #1074 and #1146 is tracked in
[#1254](https://github.com/CultureBotAI/culturebotai-claw/issues/1254).

## Public membership decision

The maintainer approved including ScaleupMech in the public fleet upon
admission. The [December 28 candidate](../reviews/2026-12-28-scaleup-admission/candidate.yaml)
sets `public_projection_tags` to `[]` and omits `exclude-from-public`. The November
candidate records the earlier exclusion proposal and
its generator reproduces that historical decision.

At admission, verify that `scaleupmech` appears in both the full manifest and
its [public projection](PUBLIC_FLEET_OUTPUT.md). The X-Mech directory already
lists the project. Count it as a public CLAW member once the canonical
registration lands and the site refreshes its pinned manifest. Protected audit
and installation requirements follow below.

## December 28 installation check

The [installation inventory](../reviews/2026-12-28-scaleup-admission/evidence.json)
records the public [native commit](https://github.com/CultureBotAI/ScaleupMech/tree/9152d1bca15f2f15419a2c59ff51b1cd0f6880c8),
its Git tree, and the installed and proposed hashes and modes. All 22 installed
files match the immutable source named in the native pin and the inventory
in the retained audit policy. The registry has no committed scale transfers.
Comparison with CLAW `67d47940aa9e94e5dd783f8e514b6628bdfcc0cd` calls for
updates to the standalone checker, backlog prompt, shared schema and queue
admission controller. Recalculate the comparison when publishing a new source.

From a CLAW checkout containing both source revisions and a native clone with
its canonical HTTPS origin, run

```sh
uv run python scripts/adhoc/verify_scaleup_transition_20261228.py /path/to/ScaleupMech --verify
```

This reads committed trees, checks GitHub identity and main before and after
inspection, and compares both review files. A changed main needs a fresh
capture. The tests load the candidate into a temporary manifest and verify
that it appears once in both views. Only `vendored_sync` is proposed.
Neither the evidence nor the temporary projection selects an audit transport,
supplies a receipt or admits a member.

## November 15 starting point

At the recorded acquisition time, `CultureBotAI/ScaleupMech` is public,
repository ID `1450887724`, with default `main` at
`3a512d53e9b9d797cace768fea896a196ec24588`. The native scaffold and template
adoption are present. The committed tree contains the package
`src/scaleupmech`, its LinkML schema, native validation, tests, review helpers,
and the required instruction/skill symlinks. The record inventory is
`data/scale_transfers/*.yaml`; the inspected tree has no matching records.
This is a committed-tree inventory, independent of ignore rules; local ignored
or uncommitted native files were not inspected.

All 22 proposed native governance artifact paths exist. Four content hashes
differ from this review's canonical CLAW source: the standalone checker,
backlog prompt, shared schema, and merge-queue admission controller. These are
version differences, not evidence of corrupt native artifacts. The native pin
still names `88e719d5480d0008d6ce082510dcd066775f232b`. Existing files and a pin
do not establish installation of a new canonical admission.

The candidate retains scale-transfer-specific capability decisions from #1076
while replacing obsolete statements about an empty main or missing scaffold.
Native implementation and compatibility with shared general-agent adapters
remain separate. Only the future governance obligation is enabled in the
candidate; scientific and execution capabilities require their own evidence.
The workflow mapping comes from the committed `validate-strict` job, including
its unconditional pull-request and merge-group triggers. No remote queue rule
is enabled here.

## Required protected-framework change

### Review the public audit route before activation

The first protected adapter in #1534 shipped disabled. The second review
binds the public route to the published source in #1536, commit
`80c13d234d7cd0a71878da93797129f46c46121c`. The raw
`src/kg_microbe_governance/vendored_artifacts.json` must have SHA-256
`f70e323df4a6f2fa1ab8569fa1aa776588ce564b02c941e297e7879350e83795`.
The December 28 proposed file set has a fixed
fingerprint reproduced by `scripts/adhoc/scaleup_review_profile_20261228.py`
from CLAW `67d47940aa9e94e5dd783f8e514b6628bdfcc0cd`. This fingerprint covers
the repository identity, package, pin path and each file's identifier, source,
target, digest and mode. It grants no checkout authority on its own.

The protected check authenticates the exact snapshot independently of
candidate changes, including changes to other memberships. A candidate
may include GapMech while retaining the exact reviewed ScaleupMech profile.
Only after this binding is installed may the registration proceed to
native installation and membership review. Never use the
historical pin as the new source. Keep independent changes to the canonical
files on hold for a new profile review if the fingerprints differ.

The existing workflow still refuses a legacy fallback for the reserved
identity. Public acquisition requires the fixed source and profile, a matching
CLAW source snapshot, and anonymous GitHub metadata for public repository
`1450887724` on `main`. The adapter checks all committed bytes and modes,
including the exact pin, before reporting a candidate. A public row cannot
use pending bootstrap or satisfy an old private obligation. A run that needs
both routes for this identity stops. The earlier policy and receipt files
stay unchanged. A later membership PR must separately bind the declaration,
preserve all older cohorts and pass the complete audit.

### Remaining admission constraints

The current mechanism cannot honestly treat this repository as the old empty
bootstrap. Do not republish the historical Scaleup declaration unchanged.

1. `private_audit_coverage.obligation` and
   `automatic_fleet_component` reserve the Scaleup identity for the fixed
   private-audit policy, regardless of its current GitHub visibility. A
   separately reviewed protected transition must explicitly select public
   acquisition for a new Scaleup admission while retaining the old policy and
   its evidence. A public-site exclusion tag must never choose the governance
   transport. Candidate code, a live visibility response, or an unreviewed pin
   must not grant this authority.
2. `consumer_admission.bootstrap_pending` requires the exact recorded bootstrap
   commit to contain none of its governed artifacts or pin. The present native
   tree already contains both. A reviewed transition must either authenticate
   its existing governed source and exact retained artifact state, or require
   adoption of a newly published source before activating the admission. Missing
   artifacts, a partial installation, or arbitrary existing pins must still
   refuse. Merely replacing `bootstrap_main_ref` with today's SHA is invalid.
3. Publish an immutable canonical source for the new admission, bind its exact
   manifest, fleet-entry digest, and complete universal native obligations, then
   introduce the declaration through protected history. Preserve the sealed
   DUF/Edge/Cofactor/Assay declarations and snapshots. Do not modify the dormant
   private policy to manufacture an accepted new pin.

The prerequisite regression repair for #1174 keeps deferred private rows
explicitly unverified, with zero checked artifacts. Protected source binding
still runs before a deferred row can be reported; unknown admissions, incomplete
coverage, and public failures still refuse a successful full-fleet verdict.
The workflow reads its reserved repository identity from the installed protected
policy module and derives its key from that identity. A future-membership fixture
exercises both identity and key checkout guards (#1285). Neither field is repeated
as a workflow literal, and the reserved identity checks still fail closed. This
does not change private/public routing.

## Membership and installation after the prerequisite

Prepare the membership change from the refreshed candidate, rechecking native
main before publication. Reconcile `fleet.yaml`, `vendored_artifacts.json`, the
explicit admission descriptor and declaration, root configuration/example,
merge-queue policy, research and pull schemas, embedding rollout inventory, and
manifest-driven tests. Preserve sealed historical cohorts. Do not restore an
`INCOMPLETE_CONSUMERS` entry claiming the native artifact paths are missing.

Use the supported synchronizer on an identity-verified, locked native worktree
to prepare an ordinary governed pin, first in dry-run mode. Retain native
science and existing template decisions. Review its exact diff, run the native
and hosted checks, prove a repeat-run no-op, and audit all applicable consumers
against committed default branches. Admission source publication, protected
activation, downstream installation, scientific seeding, and live cycle
activation remain distinct steps.

The retained helper
`scripts/adhoc/prepare_scaleup_admission_candidate_20261115.py` reproduces the
bounded evidence and candidate from immutable inputs. It verifies repository
identity, actual root-tree identity and unchanged main before saving output;
it never writes downstream repositories or GitHub. Later captures use a new
review directory rather than rewriting committed evidence.
