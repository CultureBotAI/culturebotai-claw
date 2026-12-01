# Shared authority qualification: completed offline validation

Date: 2026-12-01. Related EdgeMech issues: [#220](https://github.com/CultureBotAI/EdgeMech/issues/220), [#228](https://github.com/CultureBotAI/EdgeMech/issues/228), and [#267](https://github.com/CultureBotAI/EdgeMech/issues/267).

This additive report records final offline validation of the separate authority
and role-witness qualification contracts. The frozen proposal documents retain
their earlier, dated pending-validation wording. Their source, test and schema
bytes were unchanged during these final checks.

The actual full pytest invocation completed with **11,968 passed, 542 skipped**
and four passed subtests in 2,348.82 seconds; pytest exited 0. Aggregate coverage
was **87.82%**, above the unchanged 70% requirement. The separate core coverage
report measured **78%**, above the unchanged 60% requirement. The existing
skips were retained; no tests were removed or skipped to satisfy this result.

The supervising command exited **1** because its immutable expected collection
listed 12,524 tests while the current checkout collected 12,510. That failure
and both inventories remain unchanged. The expectation included dynamic script
cases enumerated in the predecessor checkout. Source-backed readback accounts
for every difference: 12 predecessor-only private script paths generated 60
missing expected cases; nine current script paths generated 45 added cases;
the new role module generated one additional supported-surface case. These
enumerators include ignored files. All 59 new role tests and all 123 focused
contract tests are present in the actual full collection.

An independent coordinator disposition rederived the current expected set from
the pinned source predicates and ignored-inclusive inventories. It exactly
matched all 12,510 actual node IDs and accepted the completed current-checkout
engineering validation. This is a separate additive acceptance, not a rewritten
supervisor result or replacement run. No test rerun was used to resolve the
collection-plan discrepancy.

Full Ruff, helper Ruff, the repository's listed Mypy targets and targeted module
typing passed. The offline wheel and source distribution were built from the
exact tracked base plus ten allowlisted files and the reviewed test-only fixture
correction. Snapshot readback checked all 2,042 source files. Wheel readback enumerated
308 member names and rejected duplicate names or members under a private
`.temp` path. It compared exact bytes of six required packaged resources
and performed an actual wheel import without installation.
Build stderr is retained, including ordinary build-tool output; it is not
reported as empty. The fixture correction confines only the declared-absent
checkout test's filesystem observations; the production resolver is unchanged.

The earlier combined focused run passed 123 tests. Fresh-process guard-removal
contrasts separately demonstrated bridge-copy and bridge-independence refusal.
Original failures, mutants and command streams remain retained. The companion
hash-only provenance file identifies the exact source, fixture, terminal,
collection reconciliation, coverage and distribution evidence.

These results establish offline engineering validation only. Shared canonical
record resources and predecessor contract bytes remain unchanged. There was no
live installation, actual-source qualification, native protocol admission,
canonical save, scientific approval, calibration or production credit. Literal
literature proofs, source-wide quotation allocations, independent source-origin
and semantic-completeness review, and exact runtime registration remain required.
Public privacy review, exact committed-head readback and publication are separate;
no merge or release is authorized by this report.
