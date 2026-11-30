# Native inline-source preservation

Prepared 2026-11-30 for [EdgeMech issue228](https://github.com/CultureBotAI/EdgeMech/issues/228).

Purpose: retain the actual inline acquisition, source parsing and receipt-writing
code used by a prospective scientific worker and its source helpers. The original
commands ran through the native session. They were not rerun to prepare this
capture. Their success or scientific validity is not inferred from preservation.

`capture_native_inline_provenance_20261130.py` is the maintained **offline capture
program**, written after those commands ran. It is not their original acquisition
implementation, a substitute execution receipt, or a provider executor. It reads
explicitly copied native streams and an owned workspace; it has no subprocess,
JavaScript evaluation, network, replay, approval or Git-operation path.

## Exact private source and input/output provenance

The owned repository retains the original sources under
`scripts/adhoc/.temp/edge-salt-provenance-20261130/`. The repository's existing
`.temp/` rule was verified to ignore this nested path. These files must remain
private: commands include private workspace/library paths, and some inline data
producers contain scientific assessments. They are not candidates for an
unredacted public commit.

The interim capture has four complete copied native rollout streams: scientific
parent, ontology source helper, transform source helper and library-diagnosis
helper. A separately retained parent command-event stream complements those
sources. Forked streams include inherited history; extraction selects only events
at or after each stream's own session start. Complete raw bytes remain available
even where the extractor does not recognize a command shape.

For each recognized literal command candidate the private manifest binds the stream hash,
native line, timestamp and call ID to:

- the exact native JSONL event, including its newline;
- the exact decoded native tool source;
- the exact JSON-decoded command text, without an added newline;
- each unambiguously recognized quoted Python heredoc, byte-for-byte including
  original whitespace and its final newline, plus its command character offsets.

These are textual candidates, not proof that a command executed: a literal can
occur in a comment, unused object or untaken branch. Actual-use conclusions require
separate comparison with native command-execution records or explicit source and
result inspection. The parent event stream retains started/completed/status/exit
records; child rollouts retain native tool-call/output linkage. The capture itself
does not certify execution of any candidate.

The helper does not evaluate dynamic JavaScript or shell expansion. Unrecognized
Python command forms retain the full exact command and are marked unresolved for
body extraction. Private source copies use `.py.txt` to discourage accidental
execution; that suffix does not change their bytes. Native call IDs link the
commands to results retained in the complete copied stream. An invocation is not
automatically a successful completion.

The same private manifest pins the currently observed inputs, notes, outputs and
acquisition files by workspace-relative path, byte count and SHA256. Commands and
source manifests retain the input/output relationships. These are a dated readback
of current files, **not reconstructed historical beforeimages** of notes that the
worker updated. A live worker can change files after the observation. Subsequent
terminal capture therefore uses a new directory and preserves the interim copy.

## Interim observation

The first capture retained 176 literal command candidates and 67 quoted Python bodies from
four own-session streams, with 115 current workspace file pins. Three additional
Python-containing compound commands remain exact full-command source copies;
their body extraction was deliberately left unresolved. No dynamic exec call was
unresolved by the first extractor in these four snapshots. These counts concern the interim observation,
not final campaign completeness or scientific coverage.

| Private artifact role | SHA256 |
|---|---|
| Parent command-event snapshot | `a0abfde5a3b84ae88fef3058320c14453f88250eed7d6977eb568242e58896bb` |
| Parent native rollout snapshot | `e89c9d30775545a97ae3cb106b79451b25f07802c1fe995655f546303665f583` |
| Ontology-helper native rollout snapshot | `6c07d8c49bfdbad0151efe6e2437244a8e32c96073564e8dccb78e32447634e0` |
| Transform-helper native rollout snapshot | `10590991a96b410c0372bc0b2351c6dc845adadc8c6e20839347b205aebb01f5` |
| Library-diagnosis native rollout snapshot | `d3735aeed8faa7d36ead6438718099a470f068e010cc6e869ca7467e9cce0854` |
| Private interim source/linkage/file-pin manifest | `5c3e203c5452dd3bded60d17dc59492c4e1a3d6d7c47a039db95af009b6b205f` |
| Capture-program version actually used for the interim extraction | `76a073bcb06000ad1f5f3ad21f0e7a7ea8a0670fc1baf4f9ac7dd4dc73d6bc42` |

The actual interim capture-program version is retained privately alongside the
snapshot. Independent review identified that literal matching alone cannot prove
execution and unrelated literals could mask a dynamic call. The maintained v2
manifest therefore labels all matches as candidates, makes execution status
explicitly unestablished and conservatively reports unsupported/dynamic call
shapes even when other literals exist. Its source also corrects import whitespace.
The original interim manifest is preserved with this explicit qualification;
its exact source copies and hashes remain valid preservation evidence.
No captured acquisition or scientific command was executed by either version.

## Separate terminal capture

A new private `terminal-01` capture was taken at 2026-11-30T19:51:34Z after the
parent's genuine native task-complete event at 19:50:57.093Z and retained
turn-completed event. It does not replace `interim-01`. Its four streams contain
190 literal command candidates and 79 exact quoted Python body copies; the
manifest also records 125 current workspace file pins. These remain candidate
and observation counts, not counts of successful acquisitions or scientific
reviews. The three source-helper rollout snapshots are byte-identical to their
interim versions; the parent streams include the later work and terminal events.

All 649 captured event, tool-source, command and Python-body files passed a
separate SHA256 readback. The copied final parent streams also compared equal
to the retained originals. Scientific result and runtime disposition remain
separate audits; preserving their producer code does not approve their content.

| Private terminal artifact role | SHA256 |
|---|---|
| Parent command-event snapshot | `127e7d9a1578fec0a99205882afe490d8f58ad01cba45ca2f881d8f6a0e10ed6` |
| Parent native rollout snapshot | `6f37211540e343a961a5015426fc686d612ac7e6f1407e99d44193f58998abca` |
| Source/linkage/current-file-pin manifest | `8a4ee8a3a0753bc13155b11f83d95e2d14e02ac32e3f5de6fe08cd63b91281b1` |
| Maintained v2 capture program actually used | `3745ae42b466a91df7830a13b2a71d9b67f45554c7a3481b82d3c311293c43e5` |
| Complete 649-entry captured-source readback | `eadc500a696437cbfdd8b2cc07b499590c5e133d911e1034126d64065c391fb5` |

## Validation and limits

Three focused offline tests verify byte-preserving extraction, refusal to extract
an unquoted or unterminated heredoc, exact native event linkage, exclusion of
inherited commands, retention of unresolved dynamic calls, partial-line handling,
and refusal to overwrite a completed capture. An adversarial fixture combines
comment and unused-object literals with a dynamic actual call and requires the
ambiguity to remain visible. Removing the inherited-event filter
in a separate source copy causes the test to fail in a fresh pytest process.
The maintained helper and tests pass the repository's pinned Ruff check.

The first test invocation lacked its explicitly chosen durable temporary parent
and failed during fixture setup; the parent was created and the focused tests
passed. An initial lint run identified surplus import-block blank lines; those
were corrected. These setup/formatting failures are not acquisition results.

The parser supports the observed JSON double-quoted literal `cmd` fields and
standalone quoted Python heredocs. It is not a general JavaScript or shell parser.
The raw streams are the preservation authority for unsupported forms. Directory
selection and privacy review remain the caller's responsibilities. This record
grants no new source access, science approval, calibration credit, canonical
persistence, merge permission or change to scientific thresholds.
