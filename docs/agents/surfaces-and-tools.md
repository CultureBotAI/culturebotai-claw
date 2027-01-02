# Supported surfaces, architecture and shared console scripts

Adapted from `AGENTS.md`, which says when to read it. Code-span paths
are relative to the repository root.

## Supported versus experimental surfaces

Supported:

- `RepositorySettings` fail-closed path and Git identity validation.
- `LockManager` atomic, lease-owned file coordination.
- Plugin and agent discovery and validated CLI dry runs.
- Packaged history, QC dashboard, discussion-browser, and knowledge-gap tools.
- `kg_microbe_patches`: a ledger for generated, not-yet-applied patch sets.
  Records each run's fingerprint so a set returning unchanged is reported as an
  unapplied backlog with an age, and warns when a generated artifact predates
  its inputs. It tracks; applying a patch means changing another repository.
- `kg_microbe_consistency`: a read-only cross-record scanner. Groups records
  that plausibly denote the same substance and reports where a curated field
  disagrees. `--propose` additionally emits correct-by-analogy proposals, but
  only for the one unambiguous shape: an ontology-grounded record beside a
  registry or placeholder fallback for the same substance. Two competing
  ontology terms are surfaced and never resolved -- there is no basis in the
  data for picking a winner. `--shape embedded-ingredients` reads corpora that
  hold many grounded entries per document, such as CultureMech media, and a
  disagreement involving an `LLM_ASSISTED` grounding is counted separately:
  that record is internally consistent, so id-label correspondence cannot see
  it. Nothing is ever written to a corpus.
- `kg_microbe_write`: the shared `ValidatedWriteTransaction` -- stage every
  change, validate the complete set, then replace atomically with a recovery
  journal. Nothing is written until `commit(apply=True)`; a dry run still
  validates. It does not resolve repositories, take locks, or decide
  authorization: `RepositorySettings` and `LockManager` own those, and it
  refuses to write outside the root it is handed.
- `kg_microbe_research`: the shared provider catalogue, focus-profile
  validation, deterministic triage, execution-policy gate, packaged LinkML
  result schema, strict result validator, and append-only dry-run scaffolder.
  It makes no provider health probe or provider call and performs no provider
  network access. Values read from recognised credential environment variables
  are checked only for non-emptiness and are never emitted or retained.
- Packaged canonical vendored-artifact manifest and identity-validated,
  dry-run-first synchronization.
- A claw-governed standalone Mech execution contract for native, explicitly
  web-enabled Codex calls with schema plus semantic output validation, and
  non-billing Codex/OpenScientist canaries. It remains separate from
  `kg_microbe_research`, which does not execute providers.
- The assertion-based suite under `tests/` and fleet workflows under `.github/`.
- [TraitMech’s label check](https://github.com/CultureBotAI/TraitMech/blob/main/.github/workflows/label-correspondence.yaml)
  calls Claw’s [reusable workflow](../../.github/workflows/label-correspondence-reusable.yaml).
  Claw tests its structure here. The caller runs the check on its own records.

Experimental or disabled:

- `openclaw-cli agent run` and `pipeline run` execution without `--dry-run`.
- Environment-curation apply mode; it raises until an atomic validated writer exists.
- Unified ingredient-mapping apply mode; it raises until all YAML writes are transactional.
- Provider command construction and *execution inside `kg_microbe_research`*,
  including an executable mock provider. The package decides whether a call is
  permitted; it does not make one. The separately vendored Mech execution
  contract is supported, but runners must still consult the policy gate before
  any live provider call.
- Provider executors, domain adapters, historical-result migrations, and the
  five migrated Mech runners.
- Legacy root diagnostics, one-off migration scripts, and archived phase workflows.

Never describe an experimental path as implemented merely because a YAML agent
definition, configuration section, or placeholder method exists.

## Current architecture

```text
src/kg_microbe_agents/definitions/  packaged YAML agent definitions; declaration is not execution
cli/          discovery, status, plugin checks, and configuration validation
plugins/      validated repository adapters and coordination primitives
pipelines/    curation/orchestration workflows with explicit support status
src/          installed kg_microbe_* libraries, CLIs, and canonical governance payloads
scripts/      maintenance and migration scripts; audit before treating as supported
tests/        the only default pytest collection root
docs/         current index, guides, proposals, reviews, and archive
workspace/    gitignored runtime state
```

Key shared console scripts:

```bash
uv run kg-microbe-consistency --help
uv run kg-microbe-research --help
uv run kg-microbe-history --help
uv run kg-microbe-links --help
uv run kg-microbe-governance --help
uv run kg-microbe-kgscan --help
uv run kg-microbe-graph --help
uv run kg-microbe-qc --help
uv run kg-microbe-discussions --help
uv run kg-microbe-skills --help
uv run kg-microbe-sources --help
```

`kg-microbe-sources check --mech X` validates that Mech's `download.yaml`
source catalogue. A source is a group of one or more file blocks: `name`,
`license` and `seeder` are the source's obligations, met by any block in it,
while `url` and `status` are each block's own, and a multi-file source must say
which file each block describes. Restrictive or unresolved licences are
surfaced as warnings, since carrying licence provenance is what the catalogue
is for. A Mech that declares `source_catalogue: disabled` reports the recorded
reason and exits zero, rather than reading as a missing file.

`kg_microbe_sources.fetch` downloads one source release: bounded retries, then
size/digest/prefix/content validation, then an atomic replace with a provenance
sidecar. The transport is injectable, so the interesting behaviour is testable
offline; `curl` is only the default. `verify(path)` reads a file back against
its sidecar, which is what makes a torn promotion detectable rather than
believed.

`kg-microbe-corpus report --mech X` walks that Mech's `record_globs` and reports
record and byte counts per glob plus how each declared field is populated, as
deterministic JSON two releases can be diffed. Which fields are tabulated is the
`corpus_statistics` capability's `fields` setting -- the domain part -- and every
declared field is checked against its own corpus by a test, because a field no
record carries reports as a data problem rather than a wrong declaration. An
unreadable record is named and exits nonzero, since it is excluded from every
count above it.

`kg-microbe-pages audit --mech X` measures a built site against the budgets that
repository declares -- total bytes, file count, and per-group totals and largest
members, where a group is a glob the Mech names. A site with too few files fails
before any size limit, because an empty site is under all of them. The limits
live in the Mech; only the mechanism is here.

`kg-microbe-health report --mech X` (or `--mech claw`) reports what a repository
costs to carry: tracked files and bytes, where the weight sits by top-level
directory and by extension, and the largest tracked files. Measured from git, so
a working tree's caches and build output cannot change the answer.

`kg_microbe_graph.audit` checks a causal graph's structure: dangling edges,
duplicate node ids, orphan nodes, fragmentation, and reachability from a
declared anchor type. These are properties of a graph rather than of a schema,
so enum membership, evidence and CURIE shapes stay in each Mech. Connectivity is
undirected -- a mechanism written effect-to-cause is the same mechanism.

`kg-microbe-graph coverage --mech X` (or `--all`) reports what fraction of a
Mech's records carry a causal graph, over the records its
`causal_graph_coverage` declaration does not exempt. Applicability is never
inferred: a record leaves the denominator only through an `exempt_when` rule,
because "parent classes and habitats need no graph" is false in HabitatMech and
CellStructureMech. A graph with no edge is not coverage; a graph whose scope is
not one the Mech names as mechanistic is coverage but is counted apart, since
NONMECHANISTIC means different things in different Mechs. Graphs per record,
per-record facet combinations, and `kg_microbe_graph.audit` findings (counted
both as findings and as graphs) come with it. It reads the working tree; pass
`--root` a `git archive origin/main` snapshot when the checkout lags. A large
corpus is parsed in `--jobs` processes and the report is identical for any
value.

Every `kg-microbe-*` console script that resolves Mech roots through claw's
`.env` -- corpus, graph, health, kgx, pages, site, source-queue, sources, sssom
and writers -- finds claw through `kg_microbe_fleet.roots.claw_root()`, never
`Path(__file__).parents[2]`, which points into the virtualenv once the package
is installed from a wheel. The source checkout wins, then the checkout holding
the virtualenv, then the working directory; failing all three it answers with
a path that is never created, so no `.env` is read and every consumer refuses. `kg-microbe-skills`
is the exception: it finds the checkout being checked from the working
directory (`find_claw_root`), and its catalogue still derives `.claude/skills`
from `parents[2]` (#489).

`kg-microbe-source-queue check` judges a Mech's `curation/source_queue.tsv`:
the shared columns, repository-specific extensions, one spelling per licence class,
and the adoption gate -- an `ADOPTED` source must have terms someone checked and
the date they checked them. A candidate that intends to seed before its licence
is read is not a finding; that is what verification is for.

`kg-microbe-links taxa --mech X` (or `--all`) judges every taxon a Mech's
records cite, in the slots its manifest `taxon_links` declaration names,
against what TaxonMech holds: `retired` (an id NCBI merged into another,
judged first because TaxonMech's own scope still lists some, reported with the
current id and its own verdict), `record` (in TaxonMech's seed scope),
`species_of_strain` (below species, and its nearest ancestor that is a record,
usually its species, holds it, so a link resolves up to that record and should
say so), `above_species` (never a record by TaxonMech's rule),
`outside_domain` (an animal, plant or virus, which resolves to NCBI, not
TaxonMech), `unplaced` (a metagenome, unclassified sequence or vector under no
domain), `unattested_microbial` (a bacterium, archaeon, fungus or protist no
TaxonMech source attests, the only kind a scope change could admit) and
`absent` (not in the pinned taxdump); `--strict` fails on retired, absent and
malformed values and on a record that will not parse. A value in a declared slot that is
not an `NCBITaxon` CURIE is another identifier, counted, never a finding.
Only the declared slots are read, because a taxon in prose or in a citation
is not a link; the slots were measured from the records and are listed in
the manifest beside the capability. Everything is read from TaxonMech's
checkout (`curation/seed_scope.tsv`, `data/raw/ncbi_merged_ids.tsv`,
`data/raw/ncbitaxon_taxa.tsv`, and, only for taxa outside that inventory,
the taxdump snapshot `conf/ncbi_taxdump.yaml` pins), so the verdict is the
same on a laptop and in CI and nothing is fetched. The taxdump's nodes and
names are each read at most once per process, tens of seconds apiece.

`kg-microbe-kgx check` judges an exported KGX graph. Its subject is mostly
whether a TSV means the same thing to whoever reads it: a bare carriage return,
a literal newline inside a field, a duplicated column name, or a row count that
differs between the `csv` module and a line-splitter. Required columns are a
*subset* -- CommunityMech writes five node columns and kg-microbe's merged graph
ten, and both are valid KGX -- which is why CommunityMech's own validator, which
matches its list exactly, cannot check the merged file. CRLF is a line ending
and not a finding.

`kg-microbe-sssom check` judges a Mech's SSSOM mapping files against the
contract the fleet already keeps: the eight columns every published file
carries, a `curie_map` covering the prefixes actually used, columns that are
either SSSOM slots or declared extensions, confidences in 0..1, and no row
written twice. Slot names are read from the installed `sssom_schema` rather than
typed. Two things that look like defects and are not: a row recording no match
has no object, and two rows asserting the same triple with different
`mapping_justification` are independent evidence, not a duplicate.

`kg-microbe-writers audit` lists every script that writes a YAML record and
what it declares about doing it. A writer is detected five ways -- `yaml.dump`,
a dump written to a path, the Mech's own save helper, an in-place edit of a
globbed YAML, and a write to a path built from a `.yaml` name. Each Mech's
`audit_writers.py` implements a different subset, which is why they disagree;
the shared rule is the union, and `--why` reports which technique found a row.

`kg-microbe-site check` judges a built site: a title, a declared language, alt
text, headings that do not skip a level, references that resolve, and no
dependency on a third party to render. `site_path` is the set of pages to check
and `published_root` is what a site-absolute reference means and how far a
relative one may climb; they differ when a repository checks part of what it
publishes. Run it on build output. On template
sources it reports pages the build has not created yet and unrendered
expressions as dangling references, which is the check being run one step too
early rather than a defect. A repository declares a deliberate CDN through
`allowed_hosts` in its `site_contract` capability.

`kg-microbe-skills check` validates every path and sibling-skill reference in
`.claude/`. It judges a reference against the repository it belongs to, and
reports what it could not resolve rather than calling it broken: `missing` and
`ambiguous` fail the command, `unverifiable` does not. A skill whose bare paths
are relative to another repository declares `reference-root:` in its
frontmatter -- a repository name, or `mech` for a path that exists in every
Mech. `kg-microbe-skills catalogue` lists every skill with its scope -- `claw`,
`fleet` (resolves the repositories it acts on from the manifest), or `domain`
(scientific policy for one corpus) -- plus the canonical templates and, from
the capability each declares, which Mechs need an adapter.
`kg-microbe-skills render --skill X --mech Y` prints one. It prints; installing
an adapter into a Mech checkout is a downstream mutation and goes through the
cross-repository checklist as its own change.

Existence is decided by git, not the filesystem, so the verdict is the same on
a laptop and in CI: tracked is fine, gitignored counts as a generated artifact,
and neither means no clone of that repository has it. It reads backticked
prose and shell code fences; a `cd` inside a fence moves the paths that follow,
including through a `${VAR:-default}` fallback. Non-shell fences are not read,
because they carry literal data the path rules would misread.
