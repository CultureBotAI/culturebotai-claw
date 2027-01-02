# Quote-against-source evidence validation

The `evidence_reference_validation` capability separates a populated evidence
field from a quotation matched against a retained source. Every Mech declares
an explicit status in `src/kg_microbe_fleet/fleet.yaml`; disabled and
not-applicable declarations require a reason. Three Mechs enable it:
MediaIngredientMech (MIM), the bounded canary, and CellStructureMech and
HabitatMech, adopted in the
[#729](https://github.com/CultureBotAI/culturebotai-claw/issues/729) rollout.
The other eleven are disabled, each with a measured reason that names what its
adoption needs. No Mech is assumed inapplicable merely because most of its
records originated in a database.

## Contract and limits

An enabled profile must name a repository-relative `cache_dir`. Optional
`reference_fields`, `snippet_fields` and `evidence_fields` map native fields to
the shared validator. MIM uses `references_cache`, references
`[pmid, doi, reference]`, quotes `[snippet, excerpt, supporting_text]`, and
evidence containers `[evidence]`. Field mappings are explicit selectors, not
permission to reinterpret an explanation or database assertion as a quotation.

Optional `evidence_paths` limits the gate to specific evidence containers using
dotted fields and `[]` for list members. When omitted, all occurrences of the
declared evidence-field names are in scope; this broad mode requires a reviewed
native schema mapping. MIM deliberately preserves its existing gate's scope:

```yaml
evidence_paths:
  - ontology_mapping.evidence
  - role_assignments[].evidence
  - cellular_role_assignments[].evidence
```

These are the exact selectors used by the old gate at Claw revision
`a5d562962c75a2ad9efd8160b548df5944315422`. The two role names are legacy slots,
absent from MIM's current schema and committed records. They do not certify
the current role facets. On the inspected MIM main
`4625afd492b6cf43e3b499d1425d2453d490009d`, a complete archive scan found 2,953
records and 3,290 ontology-mapping evidence rows, of which 31 had a nonempty
quote-like field. This is a shape inventory, not a quote-validation result.

Broader native evidence remains explicitly unmeasured by this bounded gate:

| Native container | Immediate evidence entries in that snapshot | Reason for separate review |
|---|---:|---|
| `nutritional_roles[].evidence` | 752 | `RoleCitation` permits reference text/URLs and an excerpt or quote. |
| `physicochemical_roles[].evidence` | 272 | Same native `RoleCitation` distinction. |
| `cellular_metabolic_roles[].evidence` | 17 | Same native `RoleCitation` distinction. |
| `discussions[].evidence` | 32 | Discussion evidence and nested argument evidence need a reviewed source adapter. |
| `culturemech_reference.evidence` | 2 scalar values | The schema defines explanatory prose, not a quotation assertion. |

The inventory above counts immediate containers, not all nested evidence.
Reports identify other evidence-container locations and shapes as outside the
declared selectors; they do not assign quote verdicts to those native types.
Causal-edge evidence is also outside MIM's declared selectors, so graph
coverage must report it as unmeasured. Expanding any selector requires review
of its native semantics and source/cache support.

The source adapters read a retained markdown abstract for the cited PMID
(`PMID_<n>.md`, header `# PMID:<n>`) or DOI (`DOI_<percent-encoded lowercase
DOI>.md`, header `# DOI:<doi>`). DOIs are case-insensitive. The `doi:` form, the
bare `10.<registrant>/<suffix>` form and resolver URLs (`doi.org`,
`www.doi.org` or `dx.doi.org`, with or without a scheme) of one DOI read one
cache. Only a resolver URL's path is the DOI -- its `#fragment` and `?query` are
not -- and only that path is percent-decoded, because a URL encodes the DOI
while `%` is a legal DOI character. A citation that carries a PMID is checked
against the PMID alone, exactly as before DOI support; DOI values beside it are
not read.
The adapter checks source identity and matches normalized quote text inside the
abstract body; title, authors and other metadata are not quote evidence. It
performs no fetch, provider call or corpus repair. Citations that are neither a
PMID nor a DOI, absent quotes, and unavailable or invalid cached sources remain
unverified; a populated citation alone cannot become a successful quote
validation. Every report states how many in-scope items carry quote text in a
configured quote slot, whatever their verdict, because a pass covers only those
([#729](https://github.com/CultureBotAI/culturebotai-claw/issues/729)).

### Adding caches

`kg-microbe-evidence-fetch --mech <mech>` is the separate, explicit command that
adds caches; the gate never runs it. It plans from the gate's own
`MISSING_CACHE` results, so it fetches exactly what the declared selectors cite,
and it is a dry run unless `--apply` is given. Before any request, both modes
check that the cache destination is a writable directory, and every dry run
checks the repository-lock setup that `--apply` takes (the locks directory, its
hierarchy guard, the global lock and the Mech's lock path), so a dry run fails
wherever
`--apply` would, before anything is fetched or written. A lock another process
holds at that moment is reported only by `--apply`. An efetch reply other than a
`PubmedArticleSet` without an `ERROR` element stops the run as a provider
failure; it is never read as sources not found. `--json` may name a file outside
the Mech checkout or under its `workspace/`, never a cache, record or ledger. `--limit N` makes a canary:
when both PMIDs and DOIs are pending it covers at least one DOI, so `--limit 2`
exercises both lookup paths. `--apply` holds the Mech's repository lock. It
calls NCBI E-utilities anonymously, with no e-mail address or tool registration;
`NCBI_API_KEY` only raises the rate limit and is never printed. A DOI's abstract
is accepted only from a single PubMed record that itself lists that DOI. It
never rewrites an existing cache, writes each file atomically, and writes
nothing for a record without an abstract, which therefore stays `MISSING_CACHE`.
Each file records its PubMed URL and retrieval date. A cache records what
PubMed returned; it does not clear the text's redistribution rights, which
remain each Mech's source policy.

### Known findings

A profile may declare `known_findings`, a repository-relative TSV with the
columns `record`, `reference`, `verdict`, `quote_sha256` and `issue`. It lets a
Mech adopt the gate with an existing backlog without pretending the backlog is
validated:

- A current finding listed there is reported and counted apart, never as
  validated, and does not block. Each entry names the GitHub issue that owns
  its repair, and excuses exactly one occurrence: a copy of a recorded failing
  quote blocks until it is recorded too.
- A finding that is not listed blocks as before, so new or edited quotes are
  checked from the day the gate is adopted.
- The key holds the quote's hash and not the item's position. Reordering a
  record keeps an entry; editing the quote makes it stale.
- An entry whose finding no longer occurs is stale and blocks until removed, so
  the ledger can only shrink by repair. A record that could not be read is
  never the reason an entry is called stale, and the run fails on the read
  error.
- Only quote and citation findings can be recorded (`MISSING_REFERENCE`,
  `MISSING_CACHE`, `UNSUPPORTED_REFERENCE`, `SNIPPET_NOT_IN_SOURCE`).
  `INVALID_EVIDENCE` and `INVALID_CACHE` are broken input and must be fixed.
  A `MISSING_REFERENCE` entry has an empty `reference`, because the finding is
  that there is none; every other entry names its citation.

`kg-microbe-evidence --record-known-findings --issue <url>` plans the ledger
from the current findings (keep, add, drop stale) and writes it only with
`--apply`, reading, planning and writing under one hold of the Mech's
repository lock. Its dry run checks the ledger directory and the lock setup the
same way. A dry run that would leave a
current finding without an owner exits 1, and `--apply` then refuses (exit 2);
a row the writer cannot write fails the dry run too.

A cached substring match does not prove that a source supports the scientific
claim, establish the source's redistribution rights, or replace human review.
Curators still assess entailment, context, source quality and rights. Graph
coverage therefore reports evidence-field presence separately from measured
quote validation; disabled capabilities do not silently become validated or
failures. This distinction implements the concern tracked in
[#687](https://github.com/CultureBotAI/culturebotai-claw/issues/687), with
[#333](https://github.com/CultureBotAI/culturebotai-claw/issues/333) and
[#352](https://github.com/CultureBotAI/culturebotai-claw/issues/352) as context.

### Replaying the comparison through linkml-reference-validator

`python -m kg_microbe_evidence.replay --mech <mech> --root <checkout> --output-dir <dir>`
measures how linkml-reference-validator 0.10.0 would judge the comparisons this
gate makes. It changes no verdict, cache or record. The gate still selects
every evidence item and decides its verdict through `validate_corpus`. For
each item the gate compared -- verdict `OK` or `SNIPPET_NOT_IN_SOURCE` -- the
raw quote and the raw abstract body go to
`SupportingTextValidator.find_text_in_reference`, the validator's public
method for matching a quote against text already in hand, with the validator's
default configuration. Its `validate()` is not used, because that method looks
the reference up through the validator's fetcher.

Both replay and the private source check preflight all three report names
before replacing any file. Use a directory with no symlink components.
Existing outputs must be regular, single-link files, untracked and distinct
from every input, including the source map and all its articles even when
unselected or uncited. The commands stage the reports in the destination
directory and replace each file atomically. The three renames are separate.

The validator runs in a separate uv environment
(`uv run --isolated --no-project --with linkml-reference-validator==0.10.0`),
so claw's own dependency pin is neither used nor changed, and the worker
refuses any other installed version. Building that environment may need the
package index: uv resolves and downloads the validator and its dependencies
unless its cache already holds them. The environment's contents are recorded
rather than assumed: the worker's header names the Python version and every
distribution on its import path with its version, and the JSON summary keeps
that header. If the worker, environment build included, has not finished
within `--worker-timeout` seconds (default 1800), the command kills the
worker's process group and exits 2. The value must be more than 0 and at most
86400; anything else, `inf` and `nan` included, is refused with exit 2.
Cleanup requires POSIX process groups. Windows is unsupported. While waiting
for the worker, Ctrl-C, SIGTERM and SIGHUP stop uv and children still in its
group. A signal between launch and the wait can miss that cleanup. The main
thread restores the previous handlers and exits with 143 for SIGTERM or 129
for SIGHUP. Ignored signals stay ignored. Other threads install no handlers.

Inside the worker, `block_network()` makes the listed calls raise: creating
a socket with `socket.socket` or `_socket.socket`; `connect`, `connect_ex`,
`sendto` and `sendmsg` on a `socket.socket`, including one made before the
block; and `getaddrinfo`, `gethostbyname`, `gethostbyname_ex`,
`gethostbyaddr` and `getnameinfo` in both `socket` and `_socket`. The worker
calls it before importing the validator. This covers libraries that reach the
network through those calls, such as `urllib`, `http.client` and `requests`.
It does not cover the raw socket class `socket.SocketType` (the same class as
`_socket.SocketType`), from which a socket can still be made and connected,
nor native code or a child process that opens a connection itself.
The block also stops local `socket.socketpair()` calls. On systems where
`asyncio.new_event_loop()` needs a socket pair, it fails too.

Pairs travel over the worker's stdin and stdout; no cache is converted to the
validator's format. Before anything is sent, every recovered pair is checked
against the gate's row: the quote and the cache must hash as the gate
recorded, and claw's comparison of the pair must give the gate's verdict.

The three reports omit quote and abstract bodies. Before sharing, check
record paths, keys in `location` and raw references on `UNSUPPORTED_REFERENCE`
rows. Replay stderr can include input text from the last line of a traceback.

`evidence_replay_<mech>.tsv` has one row per selected evidence item
(items outside the manifest's `evidence_paths` are not listed): the record
path, the item's location, the reference as the gate recorded it, the
known-finding issue, the quote and cache hashes, the gate verdict, the replay
result (`match`, `no_match` or `not_compared`) and a reason code. The JSON
summary holds the counts and reason codes, the repository, revision and input
state, and the worker's header; a record the gate could not read is listed
there by its path, with the line and column when the failure is a YAML error
that gives them. The error message is not copied, because a YAML message
quotes the offending line of the record. The Markdown table holds the same
counts, the repository, revision and input state, the validator and Python
versions, and the number of unreadable records. The revision identifies HEAD.
The Markdown and JSON (`working_tree_dirty`) report whether Git saw staged,
unstaged or untracked changes before collection. Git ignores excluded files.
The historical JSON key `gate_failing` groups non-OK quote-bearing verdicts,
including nonblocking verdicts and findings excused by the ledger.
The first table splits the
gate's `OK` items by validator match and no match; the second does the same
for `SNIPPET_NOT_IN_SOURCE` and lists the other quote-bearing verdicts as not
compared, because the gate made no comparison for them. A disagreement is a
finding to report, never something to tune away with extra normalization or
special cases. The command exits 0 whatever the counts are and 2 when it
cannot vouch for them.

#### Where full validation can give a different answer

The fleet uses claw's gate to select the quote and abstract. Replay changes
only the matcher. On a clean checkout its comparisons cover committed caches
only. A missing cache tells us nothing about whether the quote would match.

In linkml-reference-validator 0.10.0, running `validate()` or the plugin can
change both the input and the result.

- Without YAML front matter, the legacy reader takes everything after the
  first blank line. A quote found only in the title, authors, source metadata
  or `## Abstract` heading can then pass. Replay uses only the abstract body.
- A signed excerpt can support a quote that the source text did not match.
  Replay never consults signed excerpts.
- For `DOI:10.1000/abc.def`, claw reads `DOI_10.1000%2Fabc.def.md`.
  The validator's `find_cache_file` looks for `DOI_10.1000_abc.def.md`.
  A cache miss can trigger a fetch and change the text being checked.
- The plugin can reject a title or an individual quote slot. It checks
  the title when configured and each quote separately. Claw treats
  `Area in m²` and `Area in m2` as equivalent under NFKC. Replay sends
  just the first nonempty configured quote, in its original spelling.

### Comparing quotes with privately held article text

When a Mech caches only abstracts, a quote copied from the main text of an
article comes out as `MISSING_CACHE` or `SNIPPET_NOT_IN_SOURCE`, and the gate
cannot say whether the quote is wrong or the passage is simply not in front of
it. Such text may be held in a private full-text store, outside every
repository. Claw reaches it only through a **source map**, a JSON file that
whoever holds the text writes outside the repositories; the map's absolute file
paths are all claw learns about the store.

```json
{"schema_version": 1,
 "entries": [{"reference": "PMID:123", "path": "/absolute/path/to/file",
              "sha256": "<64 lowercase hex digits>", "kind": "fulltext",
              "media_type": "application/xml", "rights": "<label>"}]}
```

- `reference` is parsed as the gate parses a citation and stored in the gate's
  spelling, `PMID:<n>` or a lower-case `DOI:<doi>`.
- `path` must be absolute and in normal form. A store usually names its files
  by hash, without a suffix, which is why `media_type` is mandatory.
- The JSON summary lists `kind` (`fulltext` or `pdf`) for each attempted
  source. Only `media_type` selects the reader. Claw keeps the free label
  `rights` in memory and takes no action on it. All reports omit `rights`.
- Each JSON object must have unique member names after decoding, even inside
  ignored metadata. A duplicate stops the check before any article is read.
- When several entries share a reference, exactly one carries
  `"selected": true`.
- Unknown top-level and entry fields contribute one per occurrence to
  `unread_key_count`. Both their names and their values are private.

`kg_microbe_evidence.source_map` rejects the map as a whole, so that no quote
is compared and the command exits 2, if any entry has a relative or
non-normal path, lies in a refused place (below), names no file, or names a
file whose bytes do not hash to its `sha256`; if several entries share a
reference and not exactly one is selected; or if any field is malformed. The
same places are refused for the map file itself and for `--output-dir`.
Keep the output directory in place throughout the run. The path check
cannot prevent a later rename of the directory or its parents.

A path lies in a refused place when it is inside the Mech checkout under
examination or the claw checkout, or inside any other git checkout. Checkouts
are recognised by identity, not by spelling. Every existing directory on the
way to the path is looked at: the path as written and its ancestors, each link
it passes through and that link's target with its ancestors, and the fully
resolved path and its ancestors. If any of those directories has the device
and inode of either checkout's root, the path is refused, so a different
letter case on a case-insensitive volume, another name for the same volume or
a link from elsewhere cannot hide a checkout. If any of them holds git metadata
(a `.git` directory, or the `.git` file of a worktree or submodule), the path
is refused as well, whatever repository that is: another worktree or clone of
the same Mech, a clone of claw, or an unrelated repository. A hard link kept
outside every checkout is a separate name for the same bytes and is accepted,
as a copy would be.

The comparison runs outside the gate, as
`python -m kg_microbe_evidence.source_check --mech <mech> --root <checkout> --source-map <map> --output-dir <dir>`,
and leaves every gate verdict and the gate's exit status untouched. The gate's
`validate_corpus` picks the evidence items from the manifest profile and
supplies their current verdicts and references; a Mech whose profile is
disabled is rejected, since the gate picks nothing there. Each item falls in
exactly one class:

- **without a quote**: nothing to compare;
- **no reference the gate could use**: the item carries a quote, but the gate
  recorded no reference for it (`MISSING_REFERENCE`, or `INVALID_EVIDENCE`
  such as two different PMIDs); left out, unverified;
- **reference not in the source map**: none of the PMIDs and DOIs the item
  cites in the manifest's `reference_fields` is in the map; left out,
  unverified;
- **attempted**: at least one of them is. Among the cited references the map
  lists, the gate's own precedence picks the one compared with: a PMID before
  any DOI. An item citing an unmapped PMID and a mapped DOI is therefore
  compared with the DOI's file; an item citing a mapped PMID is compared with
  the PMID's file whatever DOIs it also cites. Two mapped DOIs with no mapped
  PMID conflict, as two DOIs do for the gate, and the item is not compared
  (`conflicting_references`).

An attempted item is matched against the mapped file by
linkml-reference-validator 0.10.0 in the replay harness's separate uv
environment, with the same network block, the Python version and a fixed
set of reader and matcher package versions in the header, and the same
`--worker-timeout` (default 1800 seconds, at most 86400). One timeout covers
environment setup and all files. On timeout the command kills the worker
group and exits 2. It handles SIGTERM and SIGHUP as in replay.
Matching runs under a default
`ReferenceValidationConfig()`, reporting the
validator's own reason codes; bracketed text is therefore dropped and whole
words are required exactly as in the replay. The worker hashes the bytes it
reads, stops the run if they have changed since the map was checked, and hands
those bytes to the validator's own reader for the declared `media_type`, which
the validator's `resolve_format` maps to a format. What each reader's text
holds decides what a match or a no match means:

| Media type | Reader | What its text holds |
|---|---|---|
| `application/xml`, `text/xml` | `XMLExtractor.extract`, as the validator's PMC and Europe PMC full-text providers call it on JATS | the article body and tables, without title or abstract, so an abstract-only quote finds no match here; the gate already compares the abstract |
| `text/html` | `HTMLExtractor().extract_full_text`, as the validator's full-text fetcher calls it on a downloaded page | the publisher's article-body container if the page has one, else the whole `article` or `main` element, kept only when it has a research section (introduction, methods, results, discussion and the like) or is a body container of two or more paragraphs; navigation, header, footer, aside, abstract and bibliography are removed, but other blocks inside that region, such as a cited-by box, stay; a page with no such region, a landing page or a list of other papers, gives no text and is not compared |
| `application/pdf` | `PDFExtractor(backend=config.pdf_backend).extract`, the call `FileSource` makes for a local PDF | all text drawn on every page, running heads, footers and download stamps included |
| `text/plain`, `text/markdown` | the bytes decoded as UTF-8, as `FileSource` reads a local text or Markdown file; the validator registers no text extractor | the whole file, markup included |

The table describes version 0.10.0. For other versions the JSON summary
(`text_coverage`) and Markdown mark coverage as unverified.
If the HTML reader lacks `extract_full_text`, HTML items
receive `no_full_text_reader` and the summaries claim no HTML coverage.

An attempted item is recorded as `not_compared`, never as a match and never
as a wrong quote, when its media type has no reader (`unsupported_format`),
when the validator's `sniff_format` recognises the bytes as some other format
(`media_type_mismatch`), when the reader returns nothing
(`no_text_extracted`) or raises (`extraction_failed`), when text bytes are
not UTF-8 (`not_utf8`), or when the reader returns fewer than 200 characters
(`too_little_text`, the worker's `MIN_TEXT_CHARACTERS`): that is a download
stamp, a cover page or an error page rather than an article. A media type the
sniffer cannot recognise is taken as declared, except that an article XML
root or article doctype in plain text or Markdown gives `media_type_mismatch`
even without an XML declaration. An item is also `not_compared`,
with the validator's own reason, when the validator rejects the quote before
comparing it with any text: nothing left once brackets are removed
(`no_quoted_text`), or too short or too long under its settings
(`too_short`, `too_long`, `part_too_long`; the default configuration sets
no length limit). The validator's matching is used as it is.

`evidence_source_check_<mech>.tsv` has a row per attempted item with the
record, location, the reference the gate recorded (`gate_reference`), the
mapped reference compared with (`source_reference`), quote hash, current gate
verdict, the outcome column `private_verdict` holding `match`, `no_match` or
`not_compared`, reason, the file's sha256, the number of characters its reader
returned (`source_characters`) and the validator version. The JSON and
Markdown summaries count each class on its own line, so an unchecked item
cannot pass for a checked one: items in the gate's scope, without a quote,
quote-bearing, with no reference the gate could use, citing nothing the map
lists, attempted, and the attempted items split into compared (match, no match)
and not compared; the outcomes are also broken down by current gate verdict.
"Compared" never includes "not compared". The summaries also list, per
reference compared with, its media type, how many items used it and how many
characters its reader returned. The field
`references_cited_by_no_quote_bearing_item` gives a count so that uncited
map identifiers stay private. Media types outside the report allowlist are
shown as `other`. A record the gate could not read
is listed in the JSON summary by path, never by its error message, as in the
replay, and makes the command exit 2.

The worker is sent paths, hashes and quotes and sends back verdicts, reason
codes, hashes and character counts only, so no article text is written or
printed. Libraries can write text from the file they read to the console: the
validator's PDF reader logs raw bytes of the page it could not parse. So the
worker disables logging, ignores warnings and points its standard output and
error descriptors at the null device before importing the validator, and
writes its own lines through duplicates of the original descriptors.
Code in the same process can still write directly to those duplicates.
The caller checks the worker prefix and refusal format but cannot identify
the writer. It shows the last recognized refusal. If none arrives on a
failed run, check uv and its offline cache. A refusal can include an
allowed reason and controlled fields such as an entry or line number.
The caller withholds paths, map values, parser messages, other library
output and unexpected exception details. The command exits 0
for any counts and 2 when it cannot stand behind them.

`tests/test_evidence_source_check.py` runs the worker under the validator the
dev extra installs, and runs the 0.10.0-specific behaviour above (XML front
matter, HTML full text, the short-text threshold, a quote rejected before
comparing, and the PDF reader's log line) through the command's own isolated
uv environment with `UV_OFFLINE=1`. Those tests are skipped only when uv is
missing or the 0.10.0 environment cannot be built from uv's cache without the
network, as on a fresh CI runner. Alternate spellings need a case-insensitive
volume or a macOS volume alias. The root alias test also runs on Linux.

## The MIM canary

The 2026-10-31 committed-main audit selected MIM because its existing strict
`qc-evidence` gate already validated cached PMID snippets and
[passed on the inspected main](https://github.com/CultureBotAI/MediaIngredientMech/actions/runs/41250979368/job/124684245425).
Its profile keeps that gate's bounded selectors, described above. The runner
and CI workflow it proved are the canonical vendored artifacts every adopter
receives. The workflow resolves the Claw revision from the consumer's
`scripts/.vendored_canon_ref` pin; it must not carry an independent hard-coded
Claw revision.

## Rollout

Every Mech was measured read-only on 2026-11-04 (UTC) with this validator,
broad candidate profiles, and abstracts fetched into a scratch cache outside
every repository. The scripts are under `scripts/adhoc/`
(`survey_evidence_shapes.py`, `measure_quote_gate.py`,
`classify_quote_mismatches.py`, `measure_culturemech_layers.py`,
`classify_traitmech_citations.py`); the results are on
[#729](https://github.com/CultureBotAI/culturebotai-claw/issues/729).

CellStructureMech and HabitatMech adopt the gate. Every one of their `evidence`
slots holds an `EvidenceItem` or `SupportingReference` whose schema defines
`snippet` as a verbatim quote, so their profiles select every slot. Each keeps a
known-findings ledger whose entries name one issue in that Mech that owns their
repair.

HabitatMech commits the abstracts its quotes cite. CellStructureMech's LICENSE
hosts only licence-verified CC0, public-domain or CC BY text, so it commits
none. Its ledger records every quote as `MISSING_CACHE` until
[CellStructureMech#3065](https://github.com/CultureBotAI/CellStructureMech/issues/3065)
hosts the abstracts whose licence allows it. HabitatMech's habitat
records are generated from its curation sources, whose evidence they carry
unchanged, so a repair goes into the curation source and is regenerated.

The gate reads the manifest's `record_globs`, so they must name a Mech's
authoritative records. CultureMech now selects the maintained recipes under
`data/normalized_yaml/` ([#779](https://github.com/CultureBotAI/culturebotai-claw/issues/779)).
Its gate remains disabled until it can check web and database citations
([#774](https://github.com/CultureBotAI/culturebotai-claw/issues/774)).

The other eleven stay disabled, and each manifest reason records the
measurement and what adoption needs:

- A source adapter for texts beyond the abstract: CommunityMech, whose failing
  quotes mostly occur in its tracked PMID text caches (full texts and abstract
  exports), and PathwayMech, most of whose failing quotes cite the full text by
  `source_locator`.
- An adapter for native excerpt caches: DUFMech binds each quote to a full-text
  excerpt with `cache_path` and `cache_sha256`.
- A source adapter for web or database citations: ProteinTraitsMech,
  AntibioticMech, NaturalProductMech and CultureMech, whose quoted items mostly
  cite such sources.
- TraitMech, whose quotes mostly cite DOIs: measure those first, then add
  supplement, full-text and database-assertion adapters for the rest.
- Nothing to check yet: TaxonMech, CMMMech and AIMech carry no quoted evidence.
  TaxonMech's evidence class already allows a verbatim snippet, CMMMech's needs
  a quote slot, and AIMech's gated concept records carry no evidence at all.
  Neither CMMMech nor AIMech carries the citation on the evidence item:
  CMMMech's `source_ref` and AIMech's curated `source_id` are keys into a
  per-record source list. So each also needs a PMID or DOI on the item or a
  reviewed adapter for that reference join
  ([#790](https://github.com/CultureBotAI/culturebotai-claw/issues/790)).

### How the rollout release landed

The single-MIM canary ran as a bounded release lane that froze the evidence
capability and the governance manifest; see
`docs/guides/VENDORED_GOVERNANCE.md`. The rollout release,
[#773](https://github.com/CultureBotAI/culturebotai-claw/pull/773), retired that
lane and returned the fleet to the coordinated contract of one shared pin. A
later adoption follows the same three steps:

1. The release enabled the adopters and extended the runner and workflow to
   them. It listed them in `INCOMPLETE_CONSUMERS` until they vendored, and
   removed the lane's declaration and audit.
   - From its merge until every Mech re-pinned, `fleet-audit` reported a
     rollout in progress.
   - Until the first re-pin, that message named MIM's canary commit as the
     commit to advance to, though the target was the release commit
     ([#775](https://github.com/CultureBotAI/culturebotai-claw/issues/775)).
2. Every Mech re-pinned to the release commit with `kg-microbe-governance
   sync`, in one PR per Mech.
   - **Pin coupling.** `kg-microbe-governance pin-coupling` ran first, once per
     outgoing pin: MIM left the canary commit `16fd7c94`, the other thirteen
     the baseline `a5d56296`. It reports every file that names the outgoing
     pin, but only a copy the Mech's own checks compare has to change. Here
     that was NaturalProductMech's `scripts/.vendored_manifest.json`, which
     must equal claw's manifest at the pin, so its re-pin re-snapshotted it
     ([#791](https://github.com/CultureBotAI/culturebotai-claw/issues/791)).
   - **Dated records.** Review and research records, provenance and commit
     permalinks that name the old pin are history, and stayed unchanged
     ([#795](https://github.com/CultureBotAI/culturebotai-claw/issues/795)).
   - **Adopters.** Their PRs committed a known-findings ledger. They added
     `scripts/run_shared_evidence_validator.py` to `[tool.ruff]
     extend-exclude` beside their other claw-governed scripts, since their
     required `qc` lint rejects it at 110 columns
     ([#788](https://github.com/CultureBotAI/culturebotai-claw/issues/788)).
     Their `qc-evidence` job had to pass on the PR and in the merge group.
   - **Abstracts.** Only HabitatMech committed its fetched abstracts.
     CellStructureMech's LICENSE hosts only licence-verified CC0,
     public-domain or CC BY text, and the abstracts were unverified. So its PR
     committed none, and recorded every quote as `MISSING_CACHE` under
     [CellStructureMech#3065](https://github.com/CultureBotAI/CellStructureMech/issues/3065)
     ([#796](https://github.com/CultureBotAI/culturebotai-claw/issues/796)).
   - **Provenance.** The re-pin and publishing scripts are
     `scripts/adhoc/repin_fleet_evidence_rollout_729.py` and
     `scripts/adhoc/open_repin_prs_evidence_rollout_729.py`.
3. A cleanup PR then removed the adopters from `INCOMPLETE_CONSUMERS` and
   removed the lane's unreachable workflow steps. Until it landed,
   `fleet-audit` stayed red even after every Mech had re-pinned. Once an
   adopter vendored the runner and workflow, the audit's completeness check
   reported its `INCOMPLETE_CONSUMERS` entry as stale.

`qc-evidence` stays advisory in the adopters after the rollout. A merge-queue
policy mapping alone changes nothing on GitHub; only a reviewed
`kg-microbe-merge-queue plan` and `apply` writes a ruleset
([#792](https://github.com/CultureBotAI/culturebotai-claw/issues/792)).

The queue checker now accepts the governed workflow's pin-derived claw checkout,
because the workflow's bytes are the governed artifact
([#793](https://github.com/CultureBotAI/culturebotai-claw/issues/793)). The
accepted digests come from the claw package that runs the plan, so a Mech
pinned to an older version of the workflow gets a blocked plan until it
re-pins ([#819](https://github.com/CultureBotAI/culturebotai-claw/issues/819)). So
making the job required in an adopter is a policy decision, not a technical
block: map it in the merge-queue policy and apply a reviewed plan.

Decide it per Mech. Once the job is required, every new or edited quote must
validate or be recorded before it can merge. In CellStructureMech nothing can be
hosted until
[CellStructureMech#3065](https://github.com/CultureBotAI/CellStructureMech/issues/3065)
is decided, so every new quote would block there.

To roll the release back, roll forward, as Rollback in
`docs/guides/VENDORED_GOVERNANCE.md` describes:

- Do not re-pin the fleet to an older commit. `fleet-audit` requires the
  manifest at the shared pin to equal the one claw's base installs. Every claw
  pull request would then fail, including one that restores the old manifest
  ([#789](https://github.com/CultureBotAI/culturebotai-claw/issues/789)).
- Do not use a plain `git revert` of the release either. It would also restore
  the retired lane's declaration, its audit and their tests
  ([#784](https://github.com/CultureBotAI/culturebotai-claw/issues/784)).
- Instead:
  1. Bring every Mech to the release commit.
  2. Merge a reviewed claw PR that restores the previous evidence profiles and
     manifest, without the lane.
  3. Re-pin every Mech to that commit. `sync` never deletes, so each adopter's
     re-pin also deletes the `qc-evidence` workflow and runner, whose job would
     fail under the restored profile. If that job is required by then,
     un-require it with a reviewed merge-queue plan and apply first
     ([#794](https://github.com/CultureBotAI/culturebotai-claw/issues/794)).

### Adopting another Mech

1. Reconcile the Mech's native evidence model, aliases and open work. Check
   that its `record_globs` name its authoritative records. Map only slots whose
   schema defines a verbatim quote, and review an adapter for anything else:
   local reference joins, full text, database assertions.
2. Against an isolated Mech worktree, run `kg-microbe-evidence-fetch` (a dry
   run, then a `--limit 2` canary, then `--apply`) and the gate,
   `kg-microbe-evidence`. Both read the profile from claw's manifest and
   refuse, with exit 2, a Mech whose capability is not enabled. Run them from a
   claw worktree on a branch that enables the candidate profile, or call the
   library functions behind them, as `scripts/adhoc/prepare_evidence_adoption.py`
   did for the [#729](https://github.com/CultureBotAI/culturebotai-claw/issues/729)
   rollout. Classify the residual findings, file one issue that owns their
   repair, and record them with `--record-known-findings`. A cached abstract
   does not clear redistribution rights. Before committing caches, read the
   Mech's source policy, including any hosting policy in its `LICENSE`, and
   check whether its Pages site publishes the repository root. Where only
   licence-verified text may be hosted, land the verified abstracts in their
   own reviewed PR first, and record the rest as `MISSING_CACHE` known
   findings. The rollout's scripts commit no abstracts under such a policy
   ([#796](https://github.com/CultureBotAI/culturebotai-claw/issues/796),
   [#808](https://github.com/CultureBotAI/culturebotai-claw/issues/808)).
3. Adopt through a coordinated re-pin as above. A Mech that lints its scripts
   excludes the vendored runner, as it does its other claw-governed files.
   To make `qc-evidence` required, map the job in the merge-queue policy and
   apply a reviewed `kg-microbe-merge-queue plan`. The checker accepts the
   governed workflow's pin-derived claw checkout
   ([#793](https://github.com/CultureBotAI/culturebotai-claw/issues/793)).
