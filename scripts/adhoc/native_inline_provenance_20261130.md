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

## Current destination requirements

Use a fresh private directory with an existing real parent outside both the
frozen stream directory and the workspace. The helper checks the ancestors
before reading streams and again before creating the directory. It refuses
Git worktrees, including ignored paths, and Git metadata. The historical
storage location below describes an earlier run. Choose a separate directory
outside the checkout for new captures.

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
| Terminal v2 helper at `aea2787d416d` | `3745ae42b466a91df7830a13b2a71d9b67f45554c7a3481b82d3c311293c43e5` |
| Complete 649-entry captured-source readback | `eadc500a696437cbfdd8b2cc07b499590c5e133d911e1034126d64065c391fb5` |

## Validation and limits

At `070d8804397a`, six focused offline test cases verified byte-preserving extraction, refusal to extract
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

The first capture of a second completed worker retained its raw streams and
extracted source files, then stopped without a completion manifest
because the original helper unnecessarily required every category directory.
That worker had no `notes` directory. The failed partial capture remains intact.
The maintained helper now records an absent category as `absent_at_capture`;
existing symlinks and non-directory entries still fail. It does not create empty
directories in the worker workspace or infer missing historical evidence. Tests
cover a genuinely missing directory, a dangling symlink and a regular file;
restoring the absent-directory refusal fails the regression in a fresh process.

The separately reviewed repair completed that worker's offline capture at
2026-11-30T20:06:36Z from the unchanged frozen terminal streams. A new extraction
directory retains 53 literal candidates and 35 quoted Python bodies, alongside
108 current workspace file pins. It explicitly records the absent notes category.
All 194 captured source entries passed independent checksum readback; the raw
streams still compared equal to their originals. The original failed extraction
and original capture-program bytes remain intact. No source acquisition or
scientific computation was repeated.

| Additional private terminal artifact role | SHA256 |
|---|---|
| Command-event snapshot | `a0f20231f10e618d5ad791de6aff1cf9b8f501ba902368cb12f45d3fa83f7340` |
| Native rollout snapshot | `d5ee4689f7b8790f903a150b60f9b804df7d6a2666bb60e8c6d18f4842e622a9` |
| Source/linkage/current-file-pin manifest | `39bd32b68531c6f70122b86facacb5494520407d8b997fdf96beefca25c25e1c` |
| Absent-category helper at `070d8804397a` | `ac2bc07b6eba4ce76fa2ef9abfafbecbe90ec5ec4cbfd845f835b93479e0a9da` |
| Complete 194-entry source readback | `b249ce68dea7cc9d3f2c7e07f08cc7240572f3872cb5138c1d1900633aa5fbff` |

A third completed worker's source was separately captured at
2026-11-30T20:21:02Z, after its genuine native task-complete event at
20:19:43.013Z. The unchanged reviewed category-aware helper retained 72 literal
candidates and 47 quoted Python bodies, with 167 current workspace file pins.
Its absent notes category is explicit. All 263 captured source entries passed
checksum readback, and both copied raw streams compared equal to their originals.
This was offline preservation only; scientific result validation is separate.

| Third private terminal artifact role | SHA256 |
|---|---|
| Command-event snapshot | `dbf6bde11c483215fc6aaff71c02dd3ceae0ab2dd8d5dbf942400c7ff6db95eb` |
| Native rollout snapshot | `0c336631120fbb9fc52a3b09e9c451fd8884759fdab8eb4e3572d9dbbcd18434` |
| Source/linkage/current-file-pin manifest | `583f5a1bedba36684a2fd13e73762d190f7a9c6156e2de16a4224a6417fe64f0` |
| Complete 263-entry source readback | `d558de7e3aeca2c0cdd3ef0ba022f91a1e4e168a6d729fc2dc5d6c8a9966dca9` |

The parser supports the observed JSON double-quoted literal `cmd` fields and
standalone quoted Python heredocs. It is not a general JavaScript or shell parser.
The raw streams are the preservation authority for unsupported forms. Directory
selection and privacy review remain the caller's responsibilities. This record
grants no new source access, science approval, calibration credit, canonical
persistence, merge permission or change to scientific thresholds.

## Subsequent completed cohort: saved sources and terminal captures

Three further terminal workspaces were captured on 2026-11-30 using the same
helper at `070d8804397a` with SHA-256 `ac2bc07b6eba4ce76fa2ef9abfafbecbe90ec5ec4cbfd845f835b93479e0a9da`.
Each complete native stream and command-event stream was copied and compared with
its original. Capture occurred after the corresponding genuine terminal event;
the observations below are preservation counts, not scientific acceptance.

| Capture time UTC | Literal candidates | Quoted heredoc bodies | Current file pins | Source entries read back | Separately copied script-namespace files |
|---|---:|---:|---:|---:|---:|
| 21:42:44.963884 | 50 | 0 | 136 | 150 | 24 |
| 21:42:45.122064 | 44 | 0 | 137 | 132 | 12 |
| 21:43:00.388514 | 51 | 0 | 144 | 153 | 9 |

Zero extracted heredoc bodies does not mean no Python was used. These workers
invoked saved source files; their private script namespaces were
copied separately, recursively compared and checksum-read back. Complete native
streams retain prior source changes and actual command/output linkage. Final
evidence/validation records and output hash lists are also privately copied;
these terminal snapshots do not manufacture historical beforeimages. No source
acquisition or scientific execution was repeated, and the capture code/tests
remain unchanged.

| Private capture manifest | SHA256 |
|---|---|
| First subsequent terminal | `793eacae9611bd20b0bfe67324b4df7410a401b5ef29ec8de4894f5c14de7c7b` |
| Second subsequent terminal | `56bdf3b4ad482e1f80adde0231398f0bc35ced4766cf4afa763adff3d416de70` |
| Third subsequent terminal | `785eefb5470e28be96d1158902087077ea57c25b0a63be4eb90b4933e1843ba8` |

Separately, a synthetic parser diagnostic's exact used helper, guarded source
snapshot and result were privately preserved without rerunning it. Their hashes
are `00f3375483c968c6515a627983bd96ef657aa59c0e0576fe8f51beab09c28df1`,
`a69723f873158f73fe015957480418659705555cc324ee01669dfe147430efc3` and
`c332266ff5cf8bcc748d2de24ac70a857b68af1d79b6f16dcb0d13e4f7d4b49f`.
The retained provenance explicitly distinguishes the reviewer's reported
invocation and observed JSON from unavailable separate shell-exit metadata.
It introduces no executable helper here and conveys no native admission,
scientific credit, private payload publication or merge permission.

One further retained-source follow-up was captured privately at
2026-11-30T22:03:18.998572Z, after native completion at22:02:18.170Z.
The same unchanged reviewed helper retained10 literal command candidates,
zero quoted heredoc bodies and17 current workspace file pins. All30 extracted
source entries passed readback. Eight saved script files and eight input/output
receipts were copied separately and compared byte-for-byte with their originals;
complete native and command-event streams also compared equal. This was offline
preservation, with no acquisition or scientific computation repeated.

| Further private terminal artifact role | SHA256 |
|---|---|
| Source/linkage/current-file-pin manifest | `e94c6f851c9ebe62086ca1a1d422c02bcc0b98c0f91edc4f73e289d149471e38` |
| Native rollout snapshot | `8d19ef8c37104851cd796ffd6ce7bf1c9b0a33d02e691093d22db6fa5a4dfce8` |
| Command-event snapshot | `07141a3b97876c78fdf4964011f16a3dc0749dd4503613ba1fc38a40b5d8b77f` |
| Saved script-namespace hash list | `b81622481a2283416a94a8d30f5c0136539e1b603b7e293e0f27c26b7cc8e3a4` |

The same candidate-extraction, historical-beforeimage and scientific-credit
limits apply. Exact private producer sources remain private; this addition is
hash-only provenance, not a new executable or scientific result publication.
