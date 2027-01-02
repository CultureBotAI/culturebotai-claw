"""Component ownership shared by the CultureMech scanner, diagrams and mapping sync."""

from collections.abc import Callable, Collection

# CultureMech's record contract, as its own occurrence table reads it
# (CultureMech scripts/record_kinds.py and scripts/ingredient_occurrences.py,
# CultureMech#605). A record whose upstream term.id is a solution id is shaped as
# a SolutionRecipe and keeps its components in `composition`; any other record
# is a MediaRecipe and keeps them in `ingredients`. Reading the field a record's
# shape does not own is wrong both ways: a MediaDive solution record carries its
# real components in `composition` and only a "See source for composition"
# placeholder in `ingredients`.
SOLUTION_TERM_PREFIXES = ('mediadive.solution:', 'MediaIngredientMech:')


def solution_term_id(record: dict) -> str:
    """The upstream solution id that makes ``record`` SolutionRecipe-shaped, else ''."""
    term = record.get('term')
    term_id = term.get('id') if isinstance(term, dict) else None
    if isinstance(term_id, str) and term_id.startswith(SOLUTION_TERM_PREFIXES):
        return term_id
    return ''


def references_scanned_record(
    solution: dict, scanned_records: Collection[str] | None, solution_records: Collection[str] | None
) -> bool:
    """Whether a nested solution names a record that this scan counts on its own.

    The rule of CultureMech#605's scanner: a ``culturemech_term`` naming a
    scanned record, then a ``term.id`` that a scanned solution record carries.
    A ``culturemech_term`` naming no scanned record falls back to the
    ``term.id``, so a stale local link cannot count a stock's components a
    second time. CultureMech's KGX export checks the same two links in the same
    order, but takes any ``CultureMech:`` id as given (#610).
    """
    local = solution.get('culturemech_term')
    if isinstance(local, dict):
        if scanned_records is None and local.get('id'):
            return True
        if scanned_records is not None and str(local.get('id', '')) in scanned_records:
            return True
    if solution_records is None:
        return bool(solution_term_id(solution))
    term = solution.get('term')
    term_id = term.get('id') if isinstance(term, dict) else None
    return isinstance(term_id, str) and term_id in solution_records


def inline_solution_compositions(
    owner: dict, is_reference: Callable[[dict], bool], prefix: str = ''
) -> list[tuple[str, list | None]]:
    """``(path, composition)`` for every stock written inline in ``owner``'s ``solutions[]``.

    Since CultureMech#577 a recipe's inline stocks hold components that exist
    nowhere else, so they are occurrences of that recipe. The walk stops at a
    reference to a scanned record, together with everything below it: that
    record's components are counted once where it is scanned, and expanding
    the reference would count them again for every medium that uses it
    (CultureMech#312).
    """
    found: list[tuple[str, list | None]] = []
    solutions = owner.get('solutions')
    if not isinstance(solutions, list):
        return found
    for index, solution in enumerate(solutions):
        if not isinstance(solution, dict) or is_reference(solution):
            continue
        path = f'{prefix}solutions/{index}'
        if 'composition' in solution:
            found.append((f'{path}/composition', solution.get('composition')))
        found.extend(inline_solution_compositions(solution, is_reference, f'{path}/'))
    return found


def recipe_ingredients(
    record: dict, record_ids: Collection[str] | None, solution_ids: Collection[str] | None
) -> list[dict]:
    """Return the original component mappings, root first, preserving repetitions.

    Without a corpus index a standalone diagram leaves explicit local links
    and upstream solution IDs to their named records. With an index, unresolved
    links fall back to inline content just as in the mapping scan.
    """
    field = "composition" if solution_term_id(record) else "ingredients"
    components = list(record.get(field) or [])

    def is_reference(stock: dict) -> bool:
        return references_scanned_record(stock, record_ids, solution_ids)

    for _, items in inline_solution_compositions(record, is_reference):
        if items is not None:
            components.extend(items)
    return components
