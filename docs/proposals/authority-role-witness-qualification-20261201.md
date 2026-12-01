# Separate role definition and identifier-bridge qualification

Date: 2026-12-01. EdgeMech issues #220, #228 and #267. This is an offline
shared-contract candidate, not an installed or registered native protocol.

The existing authority qualification contract cannot represent an original
relation CURIE together with a distinct, explicitly witnessed ontology IRI and
its RDF/XML definition context. The new closed schema and validator preserve
that distinction without widening the existing contract. The original shared
schema, validator and canonical record resources remain byte-identical.

## Exact interface

`validate_role_authority_qualification(registration_raw, policy_raw,
expected_registration_sha256=..., expected_policy_sha256=..., binding=...)`
accepts independently pinned registration and policy bytes, plus a binding
derived by the caller from actual packet, authority, bridge, complete context
and explanation replay. `validate_role_policy(raw, expected_policy_sha256)`
checks the separate closed policy before a mixed native invocation begins.

Resources are `artifacts/schema/authority_role_witness_qualification.yaml` and
`artifacts/scripts/authority_role_witness_qualification.py`. The profiles are
`kg-microbe-authority-role-witness-qualification/v1` and
`kg-microbe-authority-role-qualification-policy/v1`. These are separately named
prospective contracts. A schema filename or successful function call does not
register a native profile or authorize source use.

The closed binding retains the original packet's subject, predicate, relation
and object fields. Selected `original_field` is exactly `relation`; `entity`
is its exact original RO CURIE. `role_definition.source_entity` is the separate
IRI. The bridge preserves its identity, reference, exact raw digest, inspected
version string, namespace, original ID, source IRI, exact entry locator and
actual replay digest. No prefix expansion or predicate substitution is inferred.

The RDF source version is its embedded retained ontology release. The bridge
version may instead identify a retained representation by content digest. These
two roles never establish the original generating release or authenticate the
bridge's relationship to an ontology release. Exact correspondence is a review
obligation, not a consequence of compatible identifier spelling.

The replay binds the full definition/context and independently authored
explanation. The permitted extent remains the selected property, direct named
parent/domain/range nodes and selected axioms supported by the separate replay
adapter. This shared validator does not parse RDF or certify semantic
completeness from digests. It requires a trusted caller to perform that replay
and derive the complete packet/input/embedded-body source-instance closure.
Both authority and bridge are rejected when their bytes copy any original
source instance; different wrapper hashes do not create independence.

## Scoped eligibility

Exact eligibility requires independently reviewed source origin, source
independence, explanation authorship, bridge origin and bridge independence.
Every review receipt and replay implementation must be permitted by the
independently recognized policy. The expected policy/registration digests must
not be taken from the submitted sidecar itself. Hashes do not authenticate the
reviewer, source origin or scientific meaning without that external trust anchor.

Each coverage cell separately binds original field/ID, semantic role, axis,
dimension, assertion scope and disposition. The narrow contract allows relation
definition and modeling dimensions definition, direction, domain/range,
specificity and qualifiers. Source-report use is limited to a claim-axis
definition cell and requires a corresponding exact definition cell for the same
assertion scope. A relation witness cannot substitute for the original Biolink
predicate, either endpoint or all four roles of a complete source report.

Context-only and partial cells remain noneligible for resolved modeling or
source-report claims. Identity, biological entailment, literature and source
fidelity coverage cannot be created by this contract. A definition replay does
not automatically qualify every modeling dimension. The caller must separately
enforce the declared evidence-use axes and scope, exact runtime/protocol pins,
conflicting evidence and complete required-role coverage.

Every result retains native admission and scientific approval false, calibration
and production credit zero, complete source report false and zero structural
`verified_quotes`. Literal literature DOI/snippet/offset requirements, source-wide
quotation allocations and aliases, failed originals, source rights and licenses
remain unchanged. No old proof is converted implicitly.

## Validation and preservation

The five predecessor files were copied byte-identically into a separate owned
checkout. Their actual destination modes are retained in private receipts; no
mode-equivalence claim is made. Beforeimages and private command sources were
preserved before new authoring. The concurrently running predecessor validation
tree and its reviewed fixture correction were not changed by this work.

The combined focused run passed 123 tests: 59 new role controls and 64 unchanged
predecessor controls. Targeted Ruff passed using the existing environment that
contains Ruff. An earlier lint attempt in another existing interpreter failed
because Ruff was absent; its actual receipt remains retained and no package was
installed. These are focused results, not complete-suite acceptance.

Two separate fresh-process guard-removal contrasts retained exact original and
mutant source before execution. Removing bridge-copy exclusion caused four
intended DID-NOT-RAISE failures while five controls passed. Removing the bridge
independence prerequisite caused one intended DID-NOT-RAISE failure while five
controls passed. The final source and test bytes remained unchanged. Neither
mutation was applied in place or tested on real authority inputs.

Required final complete tests, aggregate/core coverage, full lint/type checks,
distribution resource readback, independent source/privacy review and exact
publication are separate pending steps. No merge, live installation, provider
call, actual-source proof, canonical save or scientific admission occurred.
