#!/usr/bin/env python3
"""
Build a unified ingredient mapping file across CultureMech, MediaIngredientMech,
and CommunityMech.

Outputs a TSV where each row is a unique ingredient name observed in CultureMech,
annotated with all available identifiers from MIM:
  - MIM record ID (identifier field)
  - permanent MIM owner reference (mim_record_id; comparison provenance only)
  - CHEBI ID
  - CAS-RN
  - KG-Microbe node ID
  - mapping status
  - occurrence count in CultureMech: media ingredients, solution-record
    composition, and the composition of inline stocks (see scan_culturemech)
  - source ontology term ID (as used in CultureMech media files)

Usage:
    python scripts/build_unified_ingredient_mapping.py [--output PATH] [--format tsv|yaml]
"""

import argparse
import csv
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Dict, Optional

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
# Module level stays plain paths so importing this file never requires a
# checkout; `require_mech_roots` in main() is what verifies one (#176).
CULTUREMECH_ROOT = Path(
    os.environ.get("CULTUREMECH_ROOT", REPO_ROOT.parent / "CultureMech")
)
MIM_ROOT = Path(
    os.environ.get("MEDIAINGREDIENTMECH_ROOT", REPO_ROOT.parent / "MediaIngredientMech")
)
sys.path.insert(0, str(REPO_ROOT / "src"))
from kg_microbe_fleet import require_mech_roots  # noqa: E402
from kg_microbe_utils.unified_owner_references import OwnerInputs  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from plugins.ingredient_name_normalizer import canonicalize_hydrate  # noqa: E402
from scripts import unified_source_owners  # noqa: E402

DEFAULT_OUTPUT = Path('workspace/unified_ingredient_mapping.tsv')
NON_PUBLISHABLE_MIM_SYNONYM_TYPES = {"REJECTED_LABEL"}
NON_IDENTITY_MIM_STATUSES = {"UNMAPPED", "AMBIGUOUS", "REJECTED"}
MIM_MERGE_ACTIONS = {"MERGED_INTO", "MERGED_INTO_EXISTING", "MERGED"}
STRUCTURED_MIM_SYNONYM_MARKERS = (
    'cross-references:',
    'role:',
    'properties:',
    'synonym source:',
)
REJECTIONS_PATH = Path('mappings/unified_mapping_rejections.tsv')
REJECTION_ID = re.compile(r'[A-Za-z][A-Za-z0-9.]*:[A-Za-z0-9][A-Za-z0-9._~-]*\Z')


def load_mapping_rejections(
    mim_root: Path,
    name_index: dict,
    *,
    label_index: Optional[dict] = None,
    live: Optional[tuple] = None,
    decisions: Optional[dict] = None,
) -> dict:
    """Read reviewed source-ID rejections; never infer them from prefix alone.

    The ledger preserves the rejected source ID and its curation reason outside
    the published identity columns. Older MIM checkouts may lack the ledger.
    A present but malformed or stale ledger must fail rather than silently
    republish the rejected ID. See docs/guides/UNIFIED_MAPPING_REJECTIONS.md:
    nonempty mim_id rows retain identity-wide scope; explicitly empty mim_id
    rows hold only the exact source-label/ID pair without asserting a replacement.
    """
    path = mim_root / REJECTIONS_PATH
    if not path.exists():
        if decisions:
            raise ValueError('Source-owner decisions require the original rejection ledger')
        return {}
    rejections = {}
    with path.open(encoding='utf-8', newline='') as handle:
        reader = csv.DictReader(handle, delimiter='\t')
        columns = ['ingredient_name', 'rejected_id', 'mim_id', 'reason']
        if reader.fieldnames != columns:
            raise ValueError(f'{path}: expected columns {columns}')
        for line, row in enumerate(reader, 2):
            if (None in row or any(row.get(c) is None for c in columns)
                    or any(not row[c].strip() for c in columns if c != 'mim_id')):
                raise ValueError(f'{path}:{line}: incomplete rejection')
            row = {k: v.strip() for k, v in row.items()}
            source_hold = not row['mim_id']
            key = (('source_label', _label_key(row['ingredient_name']), row['rejected_id'])
                   if source_hold else (row['mim_id'], row['rejected_id']))
            if key in rejections or not REJECTION_ID.fullmatch(row['rejected_id']):
                raise ValueError(f'{path}:{line}: duplicate or invalid rejection')
            mim = _anchor_record(row['ingredient_name'], name_index, label_index, live)
            if not source_hold:
                decision = (decisions or {}).get(row['ingredient_name'])
                if decision and (decision['ledger_label'], decision['legacy_owner_id'], decision['rejected_id']) == (
                    row['ingredient_name'], row['mim_id'], row['rejected_id']
                ):
                    owner = next(record for data, record in name_index.source_records
                                 if data.get('mim_id') == decision['permanent_owner']
                                 and data.get('mapping_status') != 'REJECTED')
                    if row['rejected_id'] in (owner['mim_id'], owner['chebi_id'], owner['kg_microbe_node_id']):
                        raise ValueError(f'{path}:{line}: migrated owner publishes the rejected ID')
                    # Keep the legacy veto and apply the same veto across all
                    # names that resolve to its verified current scientific ID.
                    rejections[(owner['mim_id'], row['rejected_id'])] = owner['mim_id']
                elif (not mim or mim['mim_id'] != row['mim_id']
                        or mim['mapping_status'] not in ('MAPPED', 'REJECTED')
                        or row['rejected_id'] == row['mim_id']):
                    raise ValueError(f'{path}:{line}: rejection disagrees with MIM identity')
            if mim and row['rejected_id'] in (mim['mim_id'], mim['chebi_id'], mim['kg_microbe_node_id']):
                raise ValueError(f'{path}:{line}: MIM still publishes the rejected ID')
            rejections[key] = row['mim_id']
    for name, decision in (decisions or {}).items():
        parent = decisions.get(decision['ledger_label'])
        if (not parent or any(parent[k] != decision[k] for k in (
                'rejected_id', 'legacy_owner_id', 'owner_sha256', 'permanent_owner', 'scientific_id'))
                or (decision['legacy_owner_id'], decision['rejected_id']) not in rejections
                or (decision['scientific_id'], decision['rejected_id']) not in rejections
                or (name != decision['ledger_label'] and
                    ('source_label', _label_key(name), decision['rejected_id']) not in rejections)):
            raise ValueError(f'{name}: reviewed source decision lacks its original rejection')
    return rejections


def _synonym_text(syn: object) -> str:
    if isinstance(syn, dict):
        return (syn.get('synonym_text') or '').strip()
    if isinstance(syn, str):
        return syn.strip()
    return ''


def _is_publishable_mim_synonym(syn: object) -> bool:
    if (
        isinstance(syn, dict)
        and (syn.get('synonym_type') or '').strip().upper()
        in NON_PUBLISHABLE_MIM_SYNONYM_TYPES
    ):
        return False
    low = _synonym_text(syn).lower()
    return bool(low) and not any(k in low for k in STRUCTURED_MIM_SYNONYM_MARKERS)


# ---------------------------------------------------------------------------
# Step 1: Build MIM index (preferred_term + all synonyms → record)
# ---------------------------------------------------------------------------

def _is_mim_nonidentity(record: dict) -> bool:
    return (
        record.get('mapping_status') in NON_IDENTITY_MIM_STATUSES
        or (record.get('mim_id') or '').startswith('UNMAPPED')
    )


def _mim_merge_target(data: dict) -> str:
    representative = (data.get('representative') or '').strip()
    if representative:
        return representative
    # A reused ID alone does not distinguish a legacy merge from an invalid
    # record. Legacy merges also record their disposition in curation history.
    for event in reversed(data.get('curation_history', []) or []):
        if event.get('action') in MIM_MERGE_ACTIONS:
            return (data.get('identifier') or '').strip()
        if event.get('new_status') == 'REJECTED':
            # This reviewed source cleanup preserves a tombstone's status and
            # merge evidence (MIM#882, claw#711). Unknown events, incomplete
            # transitions and explicit rejection still stop the legacy scan.
            if (event.get('action') == 'REMOVED_STALE_KG_MICROBE_NODE_ID'
                    and event.get('previous_status') == 'REJECTED'):
                continue
            return ''
    return ''


def _identity_ontology_mapping(data: dict) -> dict:
    """Only equivalence mappings supply identity aliases or alternate labels.

    Missing quality preserves compatibility with older records. Explicit
    broader, narrower, and approximate mappings cannot identify one child.
    """
    mapping = data.get('ontology_mapping') or {}
    quality = (mapping.get('mapping_quality') or '').strip().upper()
    return mapping if quality in ('', 'EXACT_MATCH', 'SYNONYM_MATCH', 'LEXICAL_MATCH') else {}


def _mim_record_files(ingredients_dir: Path) -> list:
    """Read direct mapped/unmapped YAML, excluding backups and other directories.

    MIM saves gitignored backups beside its records. A recursive walk can load
    the stale copy first, making exports depend on the builder's local backups
    (MediaIngredientMech#698, claw#463).
    """
    if not ingredients_dir.is_dir():
        return []
    files = []
    for category in ('mapped', 'unmapped'):
        files.extend(sorted((ingredients_dir / category).glob('*.yaml')))
    return files


class MIMNameIndex(dict):
    """Name lookup plus every source row and its validated resolved record.

    Lookup collisions must not discard an exact-label owner or the evidence
    distinguishing a merged tombstone from an identity-free rejection.
    """

    def __init__(self):
        super().__init__()
        self.source_records: list[tuple[dict, dict]] = []
        self.owner_inputs: OwnerInputs | None = None
        self.unreadable_records: list[Path] = []
        self.literal_claimants: dict[str, set[str]] = {}

    def allows_literal_claim(self, name: str, owner_id: str, record: dict) -> bool:
        # A case-folded claimant (Maß) can differ from a source spelling (MASS)
        # under the normalization used for this owner's rejected labels.
        return (
            _normalize(name) not in record.get('_rejected_names', ())
            and self.literal_claimants.get(_label_key(name)) == {owner_id}
        )

    def check_owner_inputs(self):
        if self.owner_inputs is not None:
            self.owner_inputs.check(_mim_record_files(self.owner_inputs.root / 'data/ingredients'))


def load_mim_index(
    mim_root: Path, *, native_contract_sha256: str | None = None,
) -> tuple[dict, dict, dict]:
    """
    Load only direct mapped/unmapped records. Retired labels resolve through
    live representatives; retired IDs and nested backups never supply identities.

    Returns:
        name_index: normalized_name → MIM record dict
        chebi_index: chebi_id → MIM record dict
        ontology_index: any ontology ID (CHEBI/FOODON/ENVO) → MIM record dict
            Enables lookup when CultureMech has a FOODON term.id and MIM has
            the same ingredient under a CHEBI ID.
    """
    ingredients_dir = mim_root / 'data' / 'ingredients'
    name_index = MIMNameIndex()
    chebi_index: Dict[str, dict] = {}
    ontology_index: Dict[str, dict] = {}
    live_by_id: dict[str, tuple[dict, set[str]]] = {}
    redirects: dict[str, set[str]] = {}
    retired: list[dict] = []
    name_records: list[tuple[dict, dict, set[str]]] = []

    print("Loading MIM ingredient records...")
    count = 0
    yaml_files = _mim_record_files(ingredients_dir)
    inputs = OwnerInputs(mim_root, yaml_files, native_contract_sha256)
    name_index.owner_inputs = inputs
    for yaml_file in inputs.paths:
        data = inputs.records[yaml_file]
        if not data or not isinstance(data, dict):
            name_index.unreadable_records.append(yaml_file)
            continue

        preferred = data.get('preferred_term', '').strip()
        identifier = data.get('identifier', '').strip()
        if not preferred:
            name_index.unreadable_records.append(yaml_file)
            continue
        count += 1

        if data.get('mapping_status') == 'REJECTED':
            retired.append(data)
            target = _mim_merge_target(data)
            if identifier and target:
                redirects.setdefault(identifier, set()).add(target)
            continue

        nonidentity = (
            data.get('mapping_status') in NON_IDENTITY_MIM_STATUSES
            or identifier.startswith('UNMAPPED')
        )

        ont_mapping = _identity_ontology_mapping(data)
        ontology_id = ont_mapping.get('ontology_id', '').strip()
        ontology_label = ont_mapping.get('ontology_label', '').strip()

        # Collect distinct synonym surface forms: preferred_term, ontology_label,
        # and every publishable synonym_text.
        syn_set: set[str] = set()
        if not nonidentity and ontology_label and ontology_label.lower() != preferred.lower():
            syn_set.add(ontology_label)
        for syn in data.get('synonyms', []) or []:
            if not _is_publishable_mim_synonym(syn):
                continue
            txt = _synonym_text(syn)
            if txt.lower() == preferred.lower():
                continue
            syn_set.add(txt)

        record = {
            # Provenance of this exact owner, not a source-to-MIM assertion.
            'mim_record_id': inputs.subjects.get(yaml_file, ''),
            # Preserve local UNMAPPED identifiers, but never publish a retained
            # ontology ID as the identity of an explicitly unresolved record.
            'mim_id': identifier if not nonidentity or identifier.startswith('UNMAPPED') else '',
            'preferred_term': preferred,
            'chebi_id': identifier if not nonidentity and identifier.startswith('CHEBI:') else '',
            'cas_rn': '' if nonidentity else (data.get('chemical_properties') or {}).get('cas_rn', ''),
            'kg_microbe_node_id': '' if nonidentity else data.get('kg_microbe_node_id', ''),
            'mapping_status': data.get('mapping_status', ''),
            'synonyms': sorted(syn_set),
        }
        rejected_names = {
            _normalize(_synonym_text(syn))
            for syn in data.get('synonyms', []) or []
            if isinstance(syn, dict)
            and (syn.get('synonym_type') or '').strip().upper()
            in NON_PUBLISHABLE_MIM_SYNONYM_TYPES
        }

        # Retain nonidentity source claimants as well. A RAW_TEXT synonym on
        # an unresolved record can compete with a preferred mapped name (#1384).
        claimed = [preferred] + [_synonym_text(value) for value in data.get('synonyms') or []
                                 if _is_publishable_mim_synonym(value)]
        for literal in claimed:
            norm = _normalize(literal)
            if not norm or norm in rejected_names:
                continue
            name_index.literal_claimants.setdefault(_label_key(literal), set()).add(
                inputs.subjects.get(yaml_file, str(yaml_file)))

        name_records.append((data, record, rejected_names))
        if identifier:
            live_by_id.setdefault(identifier, (record, rejected_names))

        # An unresolved record may retain a parent ontology annotation, which
        # is not an identity and must not answer lookups for that ontology ID.
        if nonidentity:
            continue
        if record['chebi_id']:
            chebi_index.setdefault(record['chebi_id'], record)
        if ontology_id:
            ontology_index.setdefault(ontology_id, record)
        if identifier:
            ontology_index.setdefault(identifier, record)

    # New merges point at `representative`; documented legacy merges carry
    # the winner's identifier. Resolve only to live records. Missing, cyclic,
    # conflicting, or non-merge rejections remain identity-free refusals so
    # the caller cannot reintroduce a retired ID through CultureMech fallback.
    for data in retired:
        target = _mim_merge_target(data)
        resolved = None
        seen: set[str] = set()
        while target and target not in seen:
            if target in live_by_id:
                resolved = live_by_id[target]
                break
            seen.add(target)
            candidates = redirects.get(target, set())
            if len(candidates) != 1:
                break
            target = next(iter(candidates))

        if resolved is None:
            record = {
                'mim_record_id': '',
                'mim_id': '', 'preferred_term': data['preferred_term'],
                'chebi_id': '', 'cas_rn': '', 'kg_microbe_node_id': '',
                'mapping_status': 'REJECTED', 'synonyms': [],
            }
            rejected_names = set()
        else:
            record, rejected_names = resolved
            old_id = (data.get('identifier') or '').strip()
            if (not _is_mim_nonidentity(record) and old_id
                    and old_id != record['mim_id'] and not old_id.startswith('UNMAPPED')):
                record.setdefault('_retired_source_ids', set()).add(old_id)
        name_records.append((data, record, rejected_names))

    # Every active label sharing the representative identity inherits its
    # retired source IDs, including labels loaded as separate live records.
    for _, record, _ in name_records:
        canonical = live_by_id.get(record['mim_id'])
        if canonical and '_retired_source_ids' in canonical[0]:
            record['_retired_source_ids'] = canonical[0]['_retired_source_ids']

    # A live record's refused labels travel with it, so a tombstone's label-index
    # row cannot hand the survivor a name the survivor itself rejects.
    for _, record, rejected_names in name_records:
        if record.get('mapping_status') == 'MAPPED' and rejected_names:
            record.setdefault('_rejected_names', set()).update(rejected_names)

    # Active names come first, followed by aliases of resolved tombstones.
    # Explicit nonidentities must survive competing synonyms, and a retired
    # alias cannot undo a REJECTED_LABEL decision on its representative.
    for data, record, rejected_names in name_records:
        names = [data['preferred_term']]
        names.extend(
            _synonym_text(syn) for syn in data.get('synonyms', []) or []
            if _is_publishable_mim_synonym(syn)
        )
        for name in names:
            norm = _normalize(name)
            if not norm or norm in rejected_names:
                continue
            prior = name_index.get(norm)
            if prior is None or (_is_mim_nonidentity(record) and not _is_mim_nonidentity(prior)):
                name_index[norm] = record

    # Lookup exclusions must also hold in exported synonym columns, or a
    # consumer could recreate a refused identity from another ingredient's row.
    for _, record, rejected_names in name_records:
        record['synonyms'] = [
            synonym for synonym in record['synonyms']
            if _normalize(synonym) not in rejected_names
            and (
                _is_mim_nonidentity(record)
                or not _is_mim_nonidentity(name_index.get(_normalize(synonym), {}))
            )
        ]

    name_index.source_records = [(data, record) for data, record, _ in name_records]
    name_index.check_owner_inputs()
    print(f"  {count} MIM records → {len(name_index)} name entries, "
          f"{len(chebi_index)} CHEBI, {len(ontology_index)} ontology IDs\n")
    return name_index, chebi_index, ontology_index


def _normalize(s: str) -> str:
    """Normalize for matching: lowercase, collapse whitespace, canonicalize
    hydrate-notation separators. See plugins.ingredient_name_normalizer."""
    return canonicalize_hydrate(s)


# ---------------------------------------------------------------------------
# Step 2: Scan CultureMech for all ingredient occurrences
# ---------------------------------------------------------------------------

# CultureMech's record contract, as its own occurrence table reads it
# (CultureMech scripts/record_kinds.py and scripts/ingredient_occurrences.py,
# CultureMech#605). A record whose upstream term.id is a solution id is shaped as
# a SolutionRecipe and keeps its components in `composition`; any other record
# is a MediaRecipe and keeps them in `ingredients`. Reading the field a record's
# shape does not own is wrong both ways: a MediaDive solution record carries its
# real components in `composition` and only a "See source for composition"
# placeholder in `ingredients`.
SOLUTION_TERM_PREFIXES = ('mediadive.solution:', 'MediaIngredientMech:')


def _solution_term_id(record: dict) -> str:
    """The upstream solution id that makes ``record`` SolutionRecipe-shaped, else ''."""
    term = record.get('term')
    term_id = term.get('id') if isinstance(term, dict) else None
    if isinstance(term_id, str) and term_id.startswith(SOLUTION_TERM_PREFIXES):
        return term_id
    return ''


def _references_scanned_record(solution: dict, scanned_records, solution_records) -> bool:
    """Whether a nested solution names a record that this scan counts on its own.

    The rule of CultureMech#605's scanner: a ``culturemech_term`` naming a
    scanned record, then a ``term.id`` that a scanned solution record carries.
    A ``culturemech_term`` naming no scanned record falls back to the
    ``term.id``, so a stale local link cannot count a stock's components a
    second time. CultureMech's KGX export checks the same two links in the same
    order, but takes any ``CultureMech:`` id as given (#610).
    """
    local = solution.get('culturemech_term')
    if isinstance(local, dict) and str(local.get('id', '')) in scanned_records:
        return True
    term = solution.get('term')
    term_id = term.get('id') if isinstance(term, dict) else None
    return isinstance(term_id, str) and term_id in solution_records


def _component_errors(record: dict, field: str) -> list:
    """Where ``record``'s components are not lists of mappings, as ``path problem``.

    Checks the root ``field`` and every ``solutions[]`` and nested
    ``composition`` below it, references included. CultureMech's scanner and
    schema refuse such a record, so counting around it would publish numbers
    CultureMech never produces (#607). A nested ``composition`` may be null:
    CultureMech's schema allows that on a stock named only by reference, and
    whether a stock is one is known only once every file is read (#614).
    """
    def collection(value, path: str) -> list:
        if not isinstance(value, list):
            got = 'missing or null' if value is None else type(value).__name__
            return [f'{path} must be a list (got {got})']
        return [f'{path}/{index} must be a mapping'
                for index, item in enumerate(value) if not isinstance(item, dict)]

    errors = collection(record.get(field), field)

    def walk(owner: dict, prefix: str) -> None:
        solutions = owner.get('solutions')
        if solutions is None:
            return
        errors.extend(collection(solutions, f'{prefix}solutions'))
        if not isinstance(solutions, list):
            return
        for index, solution in enumerate(solutions):
            if not isinstance(solution, dict):
                continue
            path = f'{prefix}solutions/{index}'
            if solution.get('composition') is not None:
                errors.extend(collection(solution['composition'], f'{path}/composition'))
            walk(solution, f'{path}/')

    walk(record, '')
    return errors


def _inline_solution_compositions(owner: dict, is_reference, prefix: str = '') -> list:
    """``(path, composition)`` for every stock written inline in ``owner``'s ``solutions[]``.

    Since CultureMech#577 a recipe's inline stocks hold components that exist
    nowhere else, so they are occurrences of that recipe. The walk stops at a
    reference to a scanned record, together with everything below it: that
    record's components are counted once where it is scanned, and expanding
    the reference would count them again for every medium that uses it
    (CultureMech#312).
    """
    found = []
    solutions = owner.get('solutions')
    if not isinstance(solutions, list):
        return found
    for index, solution in enumerate(solutions):
        if not isinstance(solution, dict) or is_reference(solution):
            continue
        path = f'{prefix}solutions/{index}'
        if 'composition' in solution:
            found.append((f'{path}/composition', solution.get('composition')))
        found.extend(_inline_solution_compositions(solution, is_reference, f'{path}/'))
    return found


def scan_culturemech(culturemech_root: Path, *, decision_names=()) -> dict:
    """
    Returns: name → {'count': N, 'term_id': str, 'example_media': [list]}

    Counts the components CultureMech's own occurrence table counts, so the two
    cannot disagree about what a recipe contains (#604):

    - each record's root ``composition`` if it is SolutionRecipe-shaped, else
      its root ``ingredients`` -- one field, never both;
    - the ``composition`` of every stock written inline in ``solutions[]``, at
      any depth;
    - except a nested solution that references a record in the same scan, and
      everything below it, because that record counts its own components.

    Inline stocks are counted after every file has been read, so whether a
    nested solution is a reference does not depend on which file sorts first.

    Raises ``ValueError``, naming the problems found (at most 25 in the message),
    instead of counting around a record CultureMech's scanner would refuse: a
    file that is unreadable, empty or not a mapping; a missing or repeated
    ``id``; components that are not lists of mappings; an inline stock whose
    ``composition`` is null; or no records at all (#607). Skipping such a record
    would also change other records' counts, because a reference to it would no
    longer be recognised. A stock named only by reference may leave its
    ``composition`` null, as CultureMech's schema allows (#614). CultureMech's
    schema validation is not otherwise repeated.

    Root components are counted before inline stocks, each in file order. A
    medium's components, root or inline, outrank a solution record's when a
    name's ``term_id`` and example media are chosen, and within a rank the first
    one met wins (#609). Counting roots first keeps the identity each name had
    when only root components were read. Ranking media first matters because
    almost every solution-record component carries MediaDive's raw
    ``mediadive.compound:`` id where media carry their curated grounding: by
    file order alone, DNA would trade CHEBI:16991 for mediadive.compound:958.
    """
    normalized_yaml = culturemech_root / 'data' / 'normalized_yaml'
    occurrences: Dict[str, dict] = {}
    errors: list = []
    record_sources: Dict[str, str] = {}
    solution_records: set = set()
    pending = []
    medium_rank, solution_rank = 0, 1
    term_ranks: Dict[str, int] = {}
    examples: Dict[str, tuple] = {}
    reviewed_digests = {name: [] for name in decision_names}

    def count(media_id, source, field, components: list, rank: int) -> int:
        counted = 0
        for index, ing in enumerate(components):
            name = ing.get('preferred_term')
            name = name.strip() if isinstance(name, str) else ''
            if not name:
                continue

            term = ing.get('term') or {}
            term_id = term.get('id', '') if isinstance(term, dict) else ''

            if name not in occurrences:
                occurrences[name] = {
                    'count': 0,
                    'term_id': term_id,
                    'example_media': [],
                }
                term_ranks[name] = rank
                examples[name] = ([], [])

            entry = occurrences[name]
            if name in reviewed_digests:
                reviewed_digests[name].append(unified_source_owners.source_digest(
                    source, media_id, field, index, ing))
            entry['count'] += 1
            counted += 1
            # Prefer entries that have a term_id, and a medium's to a solution record's
            if term_id and (not entry['term_id'] or rank < term_ranks[name]):
                entry['term_id'] = term_id
                term_ranks[name] = rank
            listed = examples[name][rank]
            if len(listed) < 3 and media_id not in listed:
                listed.append(media_id)
        return counted

    print("Scanning CultureMech ingredient occurrences...")
    file_count = root_count = 0
    for yaml_file in sorted(normalized_yaml.rglob('*.yaml')):
        source = yaml_file.relative_to(normalized_yaml).as_posix()
        try:
            data = yaml.safe_load(yaml_file.read_text(encoding='utf-8'))
        except (OSError, ValueError, yaml.YAMLError) as exc:
            errors.append(f'{source}: unreadable ({type(exc).__name__})')
            continue
        if not isinstance(data, dict):
            got = 'nothing' if data is None else type(data).__name__
            errors.append(f'{source}: the root must be a mapping (got {got})')
            continue
        media_id = data.get('id')
        if not isinstance(media_id, str) or not media_id.strip():
            errors.append(f'{source}: no id')
            continue
        record_id = media_id.strip()
        if record_id in record_sources:
            errors.append(f'{source}: id {record_id} is also used by {record_sources[record_id]}')
            continue
        record_sources[record_id] = source

        solution_id = _solution_term_id(data)
        field = 'composition' if solution_id else 'ingredients'
        problems = _component_errors(data, field)
        if problems:
            errors.extend(f'{source}: {problem}' for problem in problems)
            continue
        file_count += 1
        rank = solution_rank if solution_id else medium_rank
        root_count += count(media_id, source, field, data[field], rank)
        if solution_id:
            solution_records.add(solution_id)
        if data.get('solutions'):
            # Only the stocks are needed later; the rest of the record can go.
            pending.append((media_id, source, {'solutions': data['solutions']}, rank))

    def refuse_if_any() -> None:
        if errors:
            shown = '\n  '.join(errors[:25])
            more = f'\n  ... and {len(errors) - 25} more' if len(errors) > 25 else ''
            raise ValueError(f'{len(errors)} problem(s) under {normalized_yaml}, so nothing '
                             f'was counted:\n  {shown}{more}')

    if not file_count and not errors:
        errors.append('no CultureMech records')
    refuse_if_any()

    def is_reference(solution: dict) -> bool:
        return _references_scanned_record(solution, record_sources, solution_records)

    inline = []
    for media_id, source, owner, rank in pending:
        for path, components in _inline_solution_compositions(owner, is_reference):
            if components is None:
                # Walked, so not a reference: CultureMech refuses a null here (#614).
                errors.append(f'{source}: {path} must be a list (got missing or null)')
            else:
                inline.append((media_id, source, path, components, rank))
    refuse_if_any()

    inline_count = 0
    for media_id, source, field, components, rank in inline:
        inline_count += count(media_id, source, field, components, rank)

    for name, entry in occurrences.items():
        medium_examples, solution_examples = examples[name]
        entry['example_media'] = (medium_examples + solution_examples)[:3]
        if name in reviewed_digests:
            entry['cohort_sha256'] = unified_source_owners.cohort_digest(reviewed_digests[name])

    print(f"  {file_count} records → {root_count} root and {inline_count} inline-stock "
          f"occurrences, {len(occurrences)} unique ingredient names\n")
    return occurrences


# ---------------------------------------------------------------------------
# Step 3: Join and resolve
# ---------------------------------------------------------------------------

# MIM label-index verdicts under which this builder lets the label's first row
# outrank a recipe's own term.id. `agree:same_substance` is deliberately left
# out although LABEL_INDEX_CONTRACT.md calls either pick right: it compares
# element totals, so it cannot tell stereoisomers apart -- `Histidine` would go
# to L-histidine over the recipe's correct stereo-unspecified CHEBI:27570.
# Under that verdict the recipe's term.id decides, as it always did.
TRUSTED_LABEL_AMBIGUITIES = frozenset({'unique', 'resolved:owned'})
LABEL_INDEX_COLUMNS = frozenset(
    {'label', 'identifier', 'preferred_term', 'mapping_status', 'ambiguity'})


def _label_key(s: str) -> str:
    """The label index's exact key: NFC, trimmed, case-folded."""
    return unicodedata.normalize('NFC', s).strip().casefold()


def load_mim_label_index(mim_root: Path) -> dict:
    """First row per label of MIM's published docs/data/label_index.csv.

    The contract is "take the first row for a label"; rows for one label are
    contiguous and ordered most-significant first. A MIM checkout without the
    file yields an empty index (``main`` says so); a file without the columns
    this builder reads is an error, not a silent fallback.
    """
    path = mim_root / 'docs' / 'data' / 'label_index.csv'
    first: dict = {}
    if not path.is_file():
        return first
    with path.open(newline='', encoding='utf-8') as fh:
        reader = csv.DictReader(fh)
        missing = LABEL_INDEX_COLUMNS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f'{path}: missing label-index column(s) {sorted(missing)}')
        for row in reader:
            first.setdefault(_label_key(row['label']), row)
    return first


def live_records(*indexes: dict) -> tuple[dict, dict, dict, dict]:
    """MIM records the label index can name, without losing source owners.

    - live MAPPED records by identifier;
    - live MAPPED records by (identifier, preferred_term) -- `identifier` is not
      a unique record key, so a label-index answer is matched to the record it
      names, not to whichever record holding that identifier loaded first;
    - explicit nonidentity records by their ``UNMAPPED_NNNN`` identifier.
    - rejected source rows by (CSV identifier, preferred_term), retaining the
      loader's validated survivor or identity-free refusal. Reused identifiers
      alone never establish that a rejected row was merged.

    The loader's complete catalogue precedes the lossy lookup dictionaries.
    Plain dictionaries still support live-record lookups, but cannot establish
    a rejected source row's merge disposition.
    """
    by_id: dict = {}
    by_id_term: dict = {}
    nonidentity: dict = {}
    retired_by_owner: dict = {}
    for index in indexes:
        sources = index.source_records if isinstance(index, MIMNameIndex) else []
        for data, record in sources:
            if data.get('mapping_status') != 'REJECTED':
                continue
            # Exporters may name either the original ID or its survivor. Both
            # must resolve through this source row's recorded disposition.
            for identifier in ((data.get('identifier') or '').strip(), record.get('mim_id')):
                if identifier:
                    retired_by_owner.setdefault(
                        (identifier, data['preferred_term'].strip()), record)
        records = [record for _, record in sources] if sources else index.values()
        for record in records:
            mim_id = record.get('mim_id') or ''
            if record.get('mapping_status') == 'MAPPED' and mim_id:
                by_id.setdefault(mim_id, record)
                by_id_term.setdefault((mim_id, record.get('preferred_term')), record)
            elif mim_id.startswith('UNMAPPED') and _is_mim_nonidentity(record):
                nonidentity.setdefault(mim_id, record)
    return by_id, by_id_term, nonidentity, retired_by_owner


def label_ruling(
    name: str,
    named: Optional[dict],
    label_index: Optional[dict],
    live: Optional[tuple],
) -> Optional[dict]:
    """MIM's published ruling on the exact label ``name``, or None to defer.

    Only a first row whose verdict is in ``TRUSTED_LABEL_AMBIGUITIES`` rules:

    - an ``UNMAPPED_NNNN`` row is MIM explicitly leaving the label without an
      identity, so the nonidentity record is returned;
    - a MAPPED row returns its exact owner from the complete loaded catalogue,
      else the record the name index found for that identifier, else the first
      live holder;
    - a REJECTED row follows only that source row's validated merge disposition.
      A non-merge rejection remains an identity-free refusal. A tombstone row
      is not followed when its survivor rejects the label (REJECTED_LABEL);
    - an undecided curation status (PENDING_REVIEW, IN_PROGRESS, NEEDS_EXPERT,
      AMBIGUOUS) never rules.
    """
    answer = (label_index or {}).get(_label_key(name))
    if not answer or answer.get('ambiguity') not in TRUSTED_LABEL_AMBIGUITIES or not live:
        return None
    by_id, by_id_term, nonidentity, retired_by_owner = live
    identifier = answer.get('identifier') or ''
    status = answer.get('mapping_status') or ''
    if status == 'REJECTED':
        record = retired_by_owner.get((identifier, answer.get('preferred_term')))
        if record is not None and not _is_mim_nonidentity(record) \
                and _normalize(answer.get('label') or '') in record.get('_rejected_names', ()):
            return None
        return record
    if identifier.startswith('UNMAPPED'):
        return nonidentity.get(identifier)
    if status != 'MAPPED':
        return None
    record = by_id_term.get((identifier, answer.get('preferred_term')))
    if record is None and named and named.get('mapping_status') == 'MAPPED' \
            and named.get('mim_id') == identifier:
        record = named
    if record is None:
        record = by_id.get(identifier)
    return record


def resolve_mim_record(
    name: str,
    term_id: str,
    name_index: dict,
    chebi_index: dict,
    ontology_index: dict,
    *,
    label_index: Optional[dict] = None,
    live: Optional[tuple] = None,
) -> Optional[dict]:
    """
    Find best MIM record for this ingredient name + optional term_id.

    Priority:
      1. MIM's published ruling on this exact label (``label_ruling``): a
         live record, or MIM's explicit nonidentity for the label
      2. A nonidentity record the loose name index lands on → no identity
      3. CultureMech CHEBI term.id → direct CHEBI index lookup
      4. Any CultureMech term.id (FOODON/ENVO) → ontology index lookup
      5. Name/synonym → name index lookup

    Step 1 is MIM's own ruling on the label. Without it a recipe's stale
    ``term.id`` outranked it: ``K2HPO4 x 3 H2O`` and ``Na2HPO4 x 7 H2O`` were
    published on their anhydrous CHEBI terms although MIM resolves both to
    hydrate records (MIM #808) -- the same defect CultureMech retired for KGX by
    resolving through the label index (CultureMech #260).
    """
    named = name_index.get(_normalize(name))
    ruled = label_ruling(name, named, label_index, live)
    if ruled is not None:
        return ruled
    if named and _is_mim_nonidentity(named):
        return named
    if term_id in (named or {}).get('_retired_source_ids', ()):
        return named

    if term_id:
        if term_id in chebi_index:
            return chebi_index[term_id]
        if term_id in ontology_index:
            return ontology_index[term_id]

    return named


def _prefix(curie: str) -> str:
    return curie.split(':', 1)[0] if ':' in curie else ''


def _published_ids(term_id: str, mim: dict | None) -> tuple[str, str]:
    """The (chebi_id, culturemech_term_id) a row publishes, MIM's ruling first.

    ``build_unified_rows`` removes explicitly rejected source IDs before calling
    this helper; the rules here apply to the remaining, unreviewed source IDs.
    This file is the source of truth for kg-microbe's ingredient groundings
    (priority 11 in its consolidator), and that consumer selects a row's
    primary with ``best_primary([chebi_id, culturemech_term_id, mim_id,
    kg_microbe_node_id, cas_rn])``: equal-tier candidates tie, and the tie
    goes to the earlier column. So a MIM correction written to ``mim_id`` lost
    to a superseded CultureMech id republished in ``chebi_id`` or
    ``culturemech_term_id`` -- every rebuild re-asserted the stale grounding
    and demoted MIM's to an xref. kg-microbe declined to reorder, since that
    would also move disagreements nobody has reviewed (kg-microbe#723). The
    only lever left is what this file publishes (MediaIngredientMech#138).

    Rules, deliberately narrow:

    - MIM MAPPED to a CURIE: ``chebi_id`` is MIM's CHEBI id (CultureMech's only
      as fallback when MIM's identity is not CHEBI). ``culturemech_term_id`` is
      withheld only when it would tie MIM's id downstream -- same prefix,
      different value. A different-prefix disagreement is left as today: the
      consumer's tier ranking already decides it, and blanking would only
      erase provenance the curation queue (CultureMech#256) still needs.
    - MIM explicitly UNMAPPED/AMBIGUOUS/REJECTED: MIM's ruling is "no identity". A raw column
      asserting one contradicts that and would win by default, since there is
      no corrected candidate at all. Both columns are withheld.
    - No MIM record: unchanged. CultureMech's term is the only opinion.

    The loader resolves documented merge labels to live representatives.
    Rejected records without a live representative cannot assert an identity.
    """
    term_id = term_id or ''
    mim_id = (mim or {}).get('mim_id') or ''
    status = (mim or {}).get('mapping_status') or ''
    ruled = (
        bool(mim)
        and status == 'MAPPED'
        and ':' in mim_id
        and not mim_id.startswith('UNMAPPED')
    )
    refused = bool(mim) and _is_mim_nonidentity(mim)

    if refused:
        return '', ''

    if ruled and mim['chebi_id']:
        chebi_id = mim['chebi_id']
    elif term_id.startswith('CHEBI:'):
        chebi_id = term_id
    elif mim and mim['chebi_id']:
        chebi_id = mim['chebi_id']
    else:
        chebi_id = ''

    cm_term_id = term_id
    if ruled and term_id and term_id != mim_id and _prefix(term_id) == _prefix(mim_id):
        cm_term_id = ''
    return chebi_id, cm_term_id


def _anchor_record(
    name: str,
    name_index: dict,
    label_index: Optional[dict],
    live: Optional[tuple],
) -> Optional[dict]:
    """The record a name resolves to before any source term.id is consulted.

    The rejection ledger is keyed on this record, so ledger validation and the
    builder agree on it: MIM's trusted ruling on the exact label (an identity
    or an explicit nonidentity), else the name index's own match.
    """
    named = name_index.get(_normalize(name))
    return label_ruling(name, named, label_index, live) or named


def build_unified_rows(
    occurrences: dict,
    name_index: dict,
    chebi_index: dict,
    ontology_index: dict,
    rejections: dict | None = None,
    label_index: dict | None = None,
    decisions: dict | None = None,
) -> list:
    """
    Join CultureMech occurrences with MIM records.

    Retired primary IDs and reviewed source-ID rejections are applied before
    identifier lookup and publication. Other IDs follow the existing MIM-ruling policy in
    ``_published_ids``.

    Returns list of row dicts, sorted by occurrence count descending.
    """
    rows = []
    if isinstance(name_index, MIMNameIndex):
        name_index.check_owner_inputs()
    matched = unmatched = 0
    live = live_records(name_index, chebi_index, ontology_index)
    unified_source_owners.validate_groups(decisions or {}, occurrences)

    for name, info in occurrences.items():
        if name in (decisions or {}):
            row = unified_source_owners.reviewed_row(name, info, decisions[name])
            rows.append(row)
            matched += bool(row['mim_record_id'])
            unmatched += not row['mim_record_id']
            continue
        term_id = info['term_id']
        if ('source_label', _label_key(name), term_id) in (rejections or {}):
            # Hold this exact pair before source-ID lookup can lend a different
            # record's identity/metadata, or raw publication can reassert the ID.
            # Independent name ownership still follows the ordinary resolver.
            term_id = ''
        named_mim = name_index.get(_normalize(name))
        anchor = _anchor_record(name, name_index, label_index, live)
        if term_id in (named_mim or {}).get('_retired_source_ids', ()) or term_id in (
            anchor or {}
        ).get('_retired_source_ids', ()):
            term_id = ''
        expected_id = (rejections or {}).get(((anchor or {}).get('mim_id'), term_id))
        if expected_id:
            # Do not let a rejected source ID select another MIM record before
            # the curated name can resolve (e.g. a real detergent record).
            term_id = ''
        mim = resolve_mim_record(
            name, term_id, name_index, chebi_index, ontology_index,
            label_index=label_index, live=live,
        )
        if expected_id and (not mim or mim['mim_id'] != expected_id):
            raise ValueError(f'{name}: rejected source ID has no matching curated identity')

        chebi_id, cm_term_id = _published_ids(term_id, mim)

        row = {
            'ingredient_name': name,
            'culturemech_term_id': cm_term_id,
            'occurrence_count': info['count'],
            'chebi_id': chebi_id,
            'mim_id': mim['mim_id'] if mim else '',
            'mim_record_id': mim.get('mim_record_id', '') if mim else '',
            'cas_rn': mim['cas_rn'] if mim else '',
            'kg_microbe_node_id': mim['kg_microbe_node_id'] if mim else '',
            'mapping_status': '',
            'synonyms': '|'.join(mim.get('synonyms', [])) if mim else '',
            'example_media': '; '.join(info['example_media']),
        }

        if mim:
            matched += 1
            if chebi_id:
                row['mapping_status'] = mim['mapping_status'] or 'MAPPED'
            else:
                # MIM has record but no CHEBI (e.g. UNMAPPED or FOODON-only)
                row['mapping_status'] = mim['mapping_status'] or 'MIM_NO_CHEBI'
        else:
            unmatched += 1
            if chebi_id:
                row['mapping_status'] = 'CHEBI_NO_MIM'
            elif term_id:
                row['mapping_status'] = 'TERM_ID_NO_MIM'
            else:
                row['mapping_status'] = 'UNMAPPED'

        rows.append(row)

    rows.sort(key=lambda r: -r['occurrence_count'])
    if isinstance(name_index, MIMNameIndex):
        name_index.check_owner_inputs()

    print(f"Resolved: {matched} matched to MIM, {unmatched} not in MIM")
    return rows


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

COLUMNS = [
    'ingredient_name',
    'occurrence_count',
    'chebi_id',       # primary chemical ID — CultureMech term.id (if CHEBI) or MIM fallback
    'cas_rn',
    'kg_microbe_node_id',
    'mim_id',         # MIM record fallback identifier
    'culturemech_term_id',
    'mapping_status',
    'synonyms',       # pipe-separated alternate labels harvested from MIM
    'example_media',
    'mim_record_id',  # registered selected-owner reference; never a mapping candidate
]


def write_tsv(rows: list, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, 'w', newline='') as f:
        writer = csv.DictWriter(
            f,
            fieldnames=COLUMNS,
            delimiter='\t',
            lineterminator='\n',
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n✅ TSV written to {output}  ({len(rows)} rows)")


def write_yaml_summary(rows: list, output: Path) -> None:
    """Write a YAML summary grouped by mapping status."""
    yaml_out = output.with_suffix('.yaml')
    from collections import Counter
    status_counts = Counter(r['mapping_status'] for r in rows)
    summary = {
        'total_unique_ingredients': len(rows),
        'status_breakdown': dict(status_counts),
        'fully_mapped': [
            {
                'name': r['ingredient_name'],
                'chebi_id': r['chebi_id'],
                'cas_rn': r['cas_rn'],
                'kg_microbe_node_id': r['kg_microbe_node_id'],
                'count': r['occurrence_count'],
            }
            for r in rows
            if r['chebi_id'] and r['cas_rn'] and r['kg_microbe_node_id']
        ][:50],  # top 50 fully mapped
    }
    with open(yaml_out, 'w') as f:
        yaml.dump(summary, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    print(f"✅ YAML summary written to {yaml_out}")


def print_coverage_report(rows: list) -> None:
    from collections import Counter
    total = len(rows)
    has_chebi = sum(1 for r in rows if r['chebi_id'])
    has_cas = sum(1 for r in rows if r['cas_rn'])
    has_kg = sum(1 for r in rows if r['kg_microbe_node_id'])
    # Keep the legacy coverage rule for ordinary rows. A reviewed owner
    # counts as a record match without publishing an external identifier.
    has_mim = sum(
        1 for r in rows
        if r['mim_id'] or (r['mapping_status'] == 'MIM_OWNER_ONLY' and r['mim_record_id'])
    )
    fully_mapped = sum(1 for r in rows if r['chebi_id'] and r['cas_rn'])
    chebi_from_cm = sum(1 for r in rows if r['chebi_id'] and r['culturemech_term_id'].startswith('CHEBI:'))
    chebi_from_mim = sum(1 for r in rows if r['chebi_id'] and not r['culturemech_term_id'].startswith('CHEBI:'))
    status_counts = Counter(r['mapping_status'] for r in rows)

    print()
    print("=" * 60)
    print("UNIFIED MAPPING COVERAGE REPORT")
    print("=" * 60)
    print(f"Total unique ingredient names:  {total}")
    print(f"Have CHEBI ID:                  {has_chebi}  ({100*has_chebi//total}%)")
    print(f"  - from CultureMech term.id:   {chebi_from_cm}")
    print(f"  - from MIM (fallback):        {chebi_from_mim}")
    print(f"Have CAS-RN:                    {has_cas}  ({100*has_cas//total}%)")
    print(f"Have KG-Microbe node ID:        {has_kg}  ({100*has_kg//total}%)")
    print(f"Matched to MIM record:          {has_mim}  ({100*has_mim//total}%)")
    print(f"Fully mapped (CHEBI + CAS):     {fully_mapped}  ({100*fully_mapped//total}%)")
    print()
    print("Status breakdown:")
    for status, count in sorted(status_counts.items(), key=lambda x: -x[1]):
        print(f"  {status:<25} {count}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description='Build unified ingredient mapping across CultureMech, MIM, and CommunityMech'
    )
    parser.add_argument('--culturemech', type=Path, default=CULTUREMECH_ROOT)
    parser.add_argument('--mim', type=Path, default=MIM_ROOT)
    parser.add_argument('--mim-stable-id-contract-sha256',
                        help='reviewed native stable_ids.py digest; required for current MIM IDs')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--format', choices=['tsv', 'yaml', 'both'], default='both',
                        help='Output format (default: both TSV and YAML summary)')

    args = parser.parse_args()
    require_mech_roots("culturemech", "mediaingredientmech", claw_root=REPO_ROOT)

    if not args.culturemech.exists():
        print(f"Error: CultureMech not found: {args.culturemech}")
        sys.exit(1)
    if not args.mim.exists():
        print(f"Error: MIM not found: {args.mim}")
        sys.exit(1)

    print("=" * 60)
    print("BUILDING UNIFIED INGREDIENT MAPPING")
    print("=" * 60)
    print()

    # Load MIM index
    name_index, chebi_index, ontology_index = load_mim_index(
        args.mim, native_contract_sha256=args.mim_stable_id_contract_sha256)
    label_index = load_mim_label_index(args.mim)
    if label_index:
        print(f"  {len(label_index)} MIM label-index labels (trusted verdicts outrank recipe term.ids)")
    else:
        print("  WARNING: no MIM docs/data/label_index.csv; recipe term.ids outrank MIM's label rulings")
    live = live_records(name_index, chebi_index, ontology_index)
    decisions = unified_source_owners.load_decisions(args.mim, name_index)
    rejections = load_mapping_rejections(
        args.mim, name_index, label_index=label_index, live=live, decisions=decisions)

    # Scan CultureMech
    occurrences = scan_culturemech(args.culturemech, decision_names=decisions)

    # Join
    rows = build_unified_rows(
        occurrences, name_index, chebi_index, ontology_index, rejections, label_index, decisions,
    )

    # Print coverage report
    print_coverage_report(rows)

    # Write output
    print()
    name_index.check_owner_inputs()
    if args.format in ('tsv', 'both'):
        write_tsv(rows, args.output)
    if args.format in ('yaml', 'both'):
        write_yaml_summary(rows, args.output)
    name_index.check_owner_inputs()


if __name__ == '__main__':
    main()
