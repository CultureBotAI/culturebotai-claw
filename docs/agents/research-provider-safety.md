# Research provider safety

Moved verbatim from `AGENTS.md`, which keeps the always-on prohibitions and
says when to read this page. Code-span paths are relative to the repository root.

A live research call may consume a quota or incur a charge. It must satisfy
three independent policy conditions:

1. **Live execution.** `authorize(...)` returns a dry run unless `apply=True`.
2. **Usage authorization.** Billing/quota classification is independent of the
   relative cost tier used for ranking. Every provider not explicitly marked
   `free` (including `metered` or `unknown`) additionally needs an explicit
   acknowledgement or a cost ceiling that admits its relative cost tier.
3. **Plan agreement.** The provider must be represented in the immutable plan
   returned by `plan_stage(...)`. Explicitly naming any eligible fallback
   instead of the recommendation, or making another triage/allowlist choice,
   requires a recorded override reason.

An override can explain a manual triage or allowlist choice; it never waives
`--no-paid`, the usage-authorization gate, a cost ceiling, or provider status.

A blocked, unavailable, or merely configured provider is refused whatever the
caller passes. Configuration is not verified availability: a non-empty
credential or discovered local CLI/package can yield only `configured`. For an
external provider, only explicitly injected, previously obtained
`AvailabilityEvidence` can yield `available`. The catalogue-only `mock` remains
a `stub` until its executable implementation lands. `KNOWN_BLOCKED` records
measured failures and outranks both configuration and injected evidence.

The installed CLI accepts prior evidence only through
`--availability-evidence PATH`. `load_availability(...)` strictly validates its
versioned JSON: every entry records status, reason, timezone-aware check/expiry
times, source, and a configuration-context label; expiry must be after the
check, no more than 24 hours later, and still in the future. Expiry is rechecked
on every lookup and immediately before an existing plan can authorize
execution. This is an explicit trusted-caller boundary, not a cryptographic
attestation or a check that the current secret matches the recorded context.
Never put credential values in an evidence file. Programmatic callers and tests
can inject non-expiring, ephemeral evidence with `StaticAvailability`.

`--no-paid` excludes every provider whose billing class is not explicitly
`free`, regardless of its relative cost tier. Because `mock` is currently the
only `free` provider and is never recommended, the flag cannot presently be
satisfied by any profile or configuration. The filter still runs -- `--no-paid`
remains a hard exclusion that no override waives -- but an empty result now
says why, in the `triage` JSON as `no_paid_unsatisfiable` and inside the
`authorize` refusal, instead of reporting a bare "recommends None" that reads
as a misconfigured profile (#152). The check reads the catalogue, so
classifying any routable provider as `free` retires the message with no code
change. Bound relative cost with `--max-cost` instead.

The `kg-microbe-research authorize` command evaluates policy only and never
invokes a provider. Its exit codes are the machine-readable half of the
contract:

| Exit | Meaning |
|---:|---|
| 0 | live execution authorized |
| 2 | a policy refusal, and nothing else |
| 3 | a permitted dry run |
| 1 | malformed or unsatisfiable input: unknown subcommand, missing or bad argument, unknown focus/stage, unknown provider in `--allow`, unreadable profile, `--no-paid` that no provider can satisfy |

Argparse exits 2 for a usage error by default, which would collide with a
policy refusal, so the parser is overridden to exit 1 (#153). A malformed
allowlist raises `PolicyInputError`, deliberately outside the `PolicyError`
hierarchy, so a caller reading exit 2 as "policy said no" never sees a typo.
`--json` still emits the same refusal payload for a malformed request; only the
exit code distinguishes it, so machine callers lose nothing.

`kg-microbe-research scaffold-result` saves a schema-valid `DRY_RUN` bundle with
an evaluation row for every catalogue provider at every stage, policy-eligible
assignments, and embedded checksum-bound profile and target input bytes.
`validate-result` checks its closed LinkML shape, lifecycle, references, profile
replay, paths, and artifact bytes. Raw `COMPLETED` capture uses `NOT_ASSESSED`;
assessed claims require named per-claim `ResearchEvidence` against independent
source snapshots. Assessment lineage is checksum-bound and preserves the raw
plan, status, runs, citations, and artifacts. The POSIX public result writer is
append-only and has no overwrite mode. Neither command calls a provider. A
saved `ResearchPlan` has `authority: audit_only`; never deserialize it into
execution authority.
Rebuild and authorize a fresh in-memory triage plan immediately before any
future provider call. See `docs/guides/DEEP_RESEARCH_RESULTS.md`.

Never call a provider to test this code. The package contains no provider health
probe or provider-call path, and every contract in `tests/` is offline and
deterministic. Inject local configuration with `environ` and `StaticProbe`, and
inject prior functional evidence separately with `StaticAvailability` or the
strict cached-evidence loader.
