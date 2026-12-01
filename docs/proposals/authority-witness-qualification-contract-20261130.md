# Authority witness qualification contract candidate — 2026-11-30

This additive shared source unit is a proposed qualification contract, not a
registered native protocol, installed runtime, qualified real source or scientific
result. It implements the narrow shared portion of the EdgeMech task196 design.
Related work: EdgeMech issues220 (calibration),228 (producer provenance),267
(authoring repair). Original native v1, canonical record schema/validator,
candidate193/194/195, scientific outputs and quotation ledgers remain unchanged.

## API and trust boundary

The pure API is
`validate_authority_qualification(registration_raw, policy_raw, *,
expected_registration_sha256, expected_policy_sha256, binding)` in
`kg_microbe_governance.artifacts.scripts.authority_witness_qualification`.
It reads only its packaged schema. It never reads an authority source, calls a
provider, writes a record or activates a protocol. JSON Schema is stored as JSON
content in the packaged YAML resource
`artifacts/schema/authority_witness_qualification.yaml`; strict JSON loading
rejects duplicate keys and nonfinite constants. Its records are closed.

Both expected digests must be supplied independently by the future reviewed caller
from an authorized immutable invocation/package trust anchor. Copying a policy
digest out of the submitted sidecar does not satisfy this obligation. The policy
lists exact registration ID/hash pairs, recognized replay implementation hashes
and independently reviewed receipt hashes. Registration declares the exact binding,
three review states (source origin, independence and explanation authorship) and
scoped coverage entries. These are externally reviewed records, not cryptographic
attestations. A digest cannot determine whether the review or source origin is
truthful. This implementation checks consistency against the trusted caller's
explicit policy; it does not authenticate people, source transport or license.

The caller-derived `binding` has exactly:

- `packet_binding`: the unchanged194 shape: occurrence_id, original_fields with
  subject/predicate/relation/object, and role/locator/hash source_instances.
- `original_field` and `entity`: exact original selected field and ID; no alias.
- `source`: identity/reference/raw sha256, recognized structural format, version,
  inspected version role and original_generating_version fixed NOT_ESTABLISHED.
- `replay`: implementation_sha256, facts_sha256, definition_sha256 (or null), and
  context_sha256 from actual caller replay.
- `explanation`: author_id, independently_authored_declared and text_sha256.

The caller must validate/reconstruct the exact packet and its raw occurrence/source
inputs, derive the complete closure including every embedded source text without
normalization, replay the actual selected facts/definition/context, and hash the
actual authored explanation. Shared validation preserves duplicate-content paths,
requires packet/input/embedded closure roles, excludes matching source copies and
compares the complete binding against registration. It cannot detect a dishonest
or incomplete caller-derived closure. Those actual operations belong in the
separately reviewed Edge adapter, not in this schema validator.

The source version distinguishes retained release from content snapshot; snapshots
must equal the actual caller-bound source hash. No version declaration proves an
original generating version. Supported format names are the frozen fact parser
names, not a statement that every current source is parseable. Definition replay
pins are presently allowed only for OBO/Biolink, matching195. XML/RO definition
support and category-to-exact-taxon bridges are not invented here.

## Coverage and eligibility

Coverage entries bind a unique coverage ID, purpose, exact original field/ID,
semantic role, axis, dimension, scope/assertion_scope, disposition and independent
review receipt. subject maps to subject; object to object; predicate and relation
map to the predicate semantic role while preserving their distinct field and ID.
A registration covers one exact selected entity, not arbitrary other roles.

CONTEXT_ONLY and PARTIAL entries remain contextual. They cannot supply resolved
identity, definition, modeling or source-report roles. QUALIFIED_EXACT requires
exact scope, all three independent review prerequisites and an allowlisted semantic
coverage review. The policy must also recognize the exact registration and replay
implementation. These are mechanical eligibility checks; the new source unit does
not manufacture actual reviewed registrations.

Identity capabilities are limited to subject/object identity. Definition
capabilities require a bound definition replay, not identifier or parent facts.
Modeling capabilities are limited to the relevant role's named dimensions; a
definition dimension also requires definition replay. Source-report capabilities
use claim identity/definition roles and need a corresponding qualified same-field,
same-assertion-scope identity/definition entry. A single such entry never proves
a complete report: the result's complete_source_report remains false. Aggregation
of all required independent role witnesses, source-instance proof and conflicting
evidence is a later native integration boundary.

The validator returns eligible_coverage separately from context_coverage, copied
from verified input records. It does not supply supports/refutes judgments or
convert evidence eligibility into scientific truth. Result status explicitly says
NOT_NATIVE_ADMISSION; native_profile_admitted and scientific_approval are false,
calibration/production credits are zero, and original generation remains unknown.

## Canonical and quotation boundaries

Canonical ReviewEvidence already has authority kind and an optional quote. The
shared canonical schema and serializer require no change for this source unit.
A later native profile must preserve source_report semantics, all six axes,
conflict handling, full proof/evidence input bindings and canonical append-only
save/readback. None is implemented or enabled here.

The contract has no paper representation, snippet or quote field. It reports zero
verified_quotes because it performs no literal-quote validation. This does not
authorize copying source prose into explanations or waive source-wide allocations,
alias accounting, failed-attempt reservations, licenses or authorship review.
Literal authority, JATS and EuropePMC proofs retain their existing native path.
No old proof is converted and no quotation ledger is read or written.

## Source provenance and validation

The schema, validator and synthetic tests are new maintained files; no frozen
candidate was modified or executed against real sources. The contrast producer
under scripts/adhoc preserves final beforeimages and an exact separately named
mutant before any fresh-process pytest execution. Its mutation removes only the
reviewed-prerequisites guard; selected tests require three meaningful refusal
failures and four unchanged positive role controls.

Focused validation receipts are retained separately by the coordinator's maintained
audit. Final focused checks passed 64 tests in0.37s; Ruff passed. The preserved
fresh-process guard mutant produced three intended DID-NOT-RAISE failures and four
positive role controls (57 deselected) in0.27s. Removing the origin/independence/
authorship prerequisite admitted exactly the three inputs the real guard rejects.
An earlier60-test run passed; the first lint run found one import-grouping issue,
whose original test bytes and failed receipt remain preserved. No scientific test
or real-source replay was performed.

Exact source pins: validator8bd0b84672de8a5d4c861a4dce2e2db0f235528ea586985ab1012334cba8f711;
schema e7280cf44f1812264b2e4715bdde417e3761c4dbb502ead21ccd4ffcb07da6fb;
tests3e46df903390cf3b79ed2b8491bba501fec06a012bfee85dcdc92bf82f613967;
contrast producer6f914fb08378df86b99c1c26b0421c6dda0656f549081591066559d7862a4426.
Focused receipt acdc5ae2be2c7903d9d6025a303d738fd9021fd0bbcf5ff2414121752f586332;
lint receipt f42812ba20355aeb0a4b7dc5af6db1a7c5034891939644239d9cb6584003f20f;
negative-control receipt f1671b6e8f4abe67fbabfe0562bf032c115c46519dc518b85bfb73973b6217dc.

The existing full CLAW wheel
patterns cover the new artifact Python and YAML files; an offline test checks these
patterns and the imported schema/profile consistency. This is not a built-wheel
inclusion claim. The separate contracts-only distribution currently names only
record_review.yaml; its future extraction/inclusion and pinned runtime adoption
remain separate work, not an implicit installation by this source unit.

Applicable final checks from AGENTS are the maintained full tests with the declared
coverage thresholds, Ruff on maintained Python, and the repository's typed-source
Mypy checks. Add the new validator to targeted type checking, and inspect actual
wheel contents/resource import after the offline build. Root owns these final
checks after frozen-source review; no duplicate full suite runs here.

A complete suite, independent
review, shared packaging/distribution pin, explicit native profile registration,
actual source qualification and any required runtime canary are separate later
steps. This candidate does not authorize installation, source replay, canonical
SAVE, scientific dispatch, publication, merge or formal A/B admission.
