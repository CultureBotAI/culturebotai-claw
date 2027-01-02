"""Maintained prose may not state a bare Mech count that the manifest contradicts.

#131 item 3. A written-out fleet size goes stale the moment the fleet changes,
and it did: the plan records that "the definition of the fleet varies between
three, four, and five Mechs" across this repository.

A count is allowed when its BASIS is stated -- a capability scope, or an
explicit scientific input set -- because then it is a claim about something
real rather than a duplicate of the manifest.

Full-fleet claims should carry no number at all: "every Mech" cannot go stale,
where "all five Mechs" silently becomes wrong the day a sixth arrives. Those
were rewritten rather than annotated.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from kg_microbe_fleet import load_fleet_manifest

ROOT = Path(__file__).resolve().parents[1]

# Maintained surfaces only. Archived reports, dated reviews, and proposals are
# historical records: a count in them was true when written and rewriting it
# would falsify the record.
MAINTAINED = (
    "CLAUDE.md",
    "README.md",
    "docs/README.md",
    "docs/guides",
    "docs/agents",
    ".claude/skills",
    ".claude/commands",
    ".github/workflows",
    # #131 item 3 says "maintained prose AND package docstrings". Leaving src/
    # out let "all five repositories" sit in the governance audit's own
    # docstrings, beside a hardcoded EXPECTED_MECH_COUNT = 5.
    "src",
    "cli",
    "plugins",
    "pipelines",
)
EXCLUDED = ("docs/archive", "docs/reviews", "docs/proposals")

# "one Mech" is not a fleet count ("a change must exist in more than one Mech"),
# so counting starts at two.
#
# Known false positive: a generic comparison -- "two Mechs' reports comparable"
# -- reads as a count and is not one. Nothing distinguishes it mechanically, so
# the escape is to reword rather than to widen the basis pattern until it
# admits everything. That happened once, in kg_microbe_health.
# "N repos" is the same claim as "N Mechs" and was missed by a pattern that
# only looked for the word Mech: `unmapped-inventory` said "all four repos"
# twice while its script read the set from a capability.
# Spelled out to twenty: stopping at "six" let "all eight Mechs" and "ten
# Mechs" through for as long as the fleet was bigger than six (#514).
_NUMBER = (
    r"(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|[2-9]|\d\d+)"
)
_COUNT = re.compile(
    # "N Mechs" is always a claim about the fleet. `\s+` rather than a space:
    # prose wraps, and "all eight\nMechs" was invisible to a per-line search.
    rf"\b{_NUMBER}(?:-|\s+)(?:Mechs?)\b"
    # "N repos" is only one when it says ALL of them. boss/SKILL.md warns
    # against "modifying two repos at once from the same worktree", which is a
    # claim about an action, not about how many exist.
    rf"|\ball\s+{_NUMBER}\s+(?:repos|repositories|checkouts|consumers)\b",
    re.IGNORECASE,
)
# A count whose basis is stated nearby is a claim about something real.
#
# "manifest" is deliberately NOT a basis. Naming the manifest beside a number
# is not evidence the number is grounded -- the manifest is the source the
# number duplicates, so pointing at it is what makes a stale copy look
# deliberate. `fleet_audit.py` read "Audit exactly the manifest's five Mech
# roots" while the manifest declared six, and this guard passed it: the word
# "manifest" in the window was treated as the basis for the count that
# contradicted it. A full-fleet claim carries no number ("every Mech"), so
# there is nothing for a manifest-adjacent count to legitimately be.
_BASIS = re.compile(
    r"capabilit|declares?\b|not_applicable|input set|enabled",
    re.IGNORECASE,
)
# A bare comparison between some Mechs is not a fleet count: "two Mechs have no
# such option set" says nothing about how many exist. The guard's own docstring
# recorded this false positive; it is now encoded rather than absorbed by a
# basis word broad enough to also admit the real defect.
_COMPARISON = re.compile(r"\b(?:two|three)\s+Mechs?\s+(?:have|has|had|wrote|carry|lack)\b", re.IGNORECASE)


def _maintained_files() -> list[Path]:
    files: list[Path] = []
    for entry in MAINTAINED:
        target = ROOT / entry
        if target.is_file():
            files.append(target)
        elif entry == ".github/workflows":
            files.extend(sorted(target.glob("*.yaml")))
            files.extend(sorted(target.glob("*.yml")))
        elif target.is_dir():
            files.extend(sorted(target.rglob("*.md")))
            files.extend(sorted(target.rglob("*.py")))
    return [
        path
        for path in files
        if not any(part in str(path.relative_to(ROOT)) for part in EXCLUDED)
    ]


def _offenders(name: object, text: str) -> list[str]:
    """Every count in ``text`` with no basis nearby, as ``name:line: text``.

    The whole text is searched, not each line, so a count that wraps onto the
    next line is still a count.
    """
    lines = text.splitlines()
    found: list[str] = []
    for match in _COUNT.finditer(text):
        number = text.count("\n", 0, match.start()) + 1
        claim = " ".join(match.group(0).split())
        # The comparison exemption reads the phrase and what follows it.
        if _COMPARISON.search(" ".join(text[match.start() : match.end() + 40].split())):
            continue
        window = "\n".join(lines[max(0, number - 4) : number + 3])
        if not _BASIS.search(window):
            found.append(f"{name}:{number}: {claim}")
    return found


def test_maintained_prose_states_the_basis_of_any_mech_count():
    offenders: list[str] = []
    for path in _maintained_files():
        offenders.extend(_offenders(path.relative_to(ROOT), path.read_text(encoding="utf-8")))

    assert not offenders, (
        "a Mech count is stated without its basis; say which capability or "
        "input set it describes, or point at the manifest:\n  "
        + "\n  ".join(offenders)
    )


@pytest.mark.parametrize(
    "text",
    [
        "coordinate that immutable pin across all eight\nMechs.",  # wraps (#514)
        "the fleet has ten Mechs",  # above six (#514)
        "all eleven repositories re-pin",
        "all six consumers",
    ],
)
def test_a_count_the_old_guard_missed_is_caught(text: str) -> None:
    assert _offenders("prose.md", text), text


@pytest.mark.parametrize(
    "text",
    [
        "every Mech re-pins",
        "two Mechs have no such option set",
        "the eight Mechs that declare the capability",
    ],
)
def test_prose_that_is_not_a_bare_fleet_count_passes(text: str) -> None:
    assert not _offenders("prose.md", text), text


def test_the_guard_checks_both_workflow_suffixes(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    workflows = tmp_path / ".github/workflows"
    workflows.mkdir(parents=True)
    for name in ("check.yml", "check.yaml"):
        (workflows / name).touch()
    assert set(_maintained_files()) == set(workflows.iterdir())


def test_the_guard_examines_a_non_trivial_number_of_files():
    """Otherwise a path change would silently make this pass over nothing."""
    files = _maintained_files()

    assert len(files) >= 10, f"only {len(files)} maintained files found"
    assert any(path.name == "CLAUDE.md" for path in files)


def test_the_fleet_size_the_prose_describes_is_the_manifest_size():
    """Pins the number the accurate prose uses to the manifest, so a Mech added
    or removed makes the documentation demonstrably wrong rather than quietly
    so."""
    assert len(load_fleet_manifest().mechs) == 20


def test_no_module_hardcodes_the_fleet_size_as_a_constant():
    """A count is a list of one number, and goes stale the same way.

    `EXPECTED_MECH_COUNT = 5` in the governance audit would have rejected a
    correct consumer set the day a sixth Mech was declared -- and accepted a
    wrong one of the right size before then.
    """
    pattern = re.compile(
        r"^[A-Z_]*(?:MECH|FLEET)[A-Z_]*(?:COUNT|SIZE|N)\s*=\s*\d+", re.MULTILINE
    )
    offenders = [
        f"{path.relative_to(ROOT)}: {pattern.search(text).group(0)}"
        for path in sorted((ROOT / "src").rglob("*.py"))
        if pattern.search(text := path.read_text(encoding="utf-8"))
    ]

    assert not offenders, (
        "derive the fleet size from the manifest instead:\n  "
        + "\n  ".join(offenders)
    )


def test_the_governance_manifest_covers_exactly_the_declared_fleet():
    """The invariant the hardcoded count was standing in for, and a stronger
    one: two manifests describing different fleets is the actual failure."""
    from kg_microbe_governance import load_governance_manifest
    from kg_microbe_governance.fleet_audit import expected_mechs

    assert set(load_governance_manifest().consumers) == set(expected_mechs())


# --------------------------------------------------------------------------
# #1060: capability reasons may not state a record or page count without its
#        measurement date or admission basis (#848 item 4, #355, #469)
# --------------------------------------------------------------------------

_REASON_RECORD_OR_PAGE_COUNT = re.compile(
    rf"\b\d{{1,3}}(?:,\d{{3}})+\b|\b{_NUMBER}\s+(?:records?|pages?)\b",
    re.IGNORECASE,
)
_REASON_COUNT_BASIS = re.compile(
    r"\bMeasured\s+\d{4}-\d{2}-\d{2}\b|\bat\s+admission\b",
    re.IGNORECASE,
)


def _reason_has_ungrounded_record_or_page_count(reason: str) -> bool:
    """True when a capability reason states a record/page count without a date or admission basis."""
    return bool(_REASON_RECORD_OR_PAGE_COUNT.search(reason)) and not bool(
        _REASON_COUNT_BASIS.search(reason)
    )


def test_capability_reasons_state_the_basis_of_any_record_or_page_count() -> None:
    manifest = load_fleet_manifest()
    offenders = [
        f"{mech_key}.{cap_name}: {cap.reason}"
        for mech_key, mech in manifest.mechs.items()
        for cap_name, cap in mech.capabilities.items()
        if cap.reason and _reason_has_ungrounded_record_or_page_count(cap.reason)
    ]

    assert not offenders, (
        "a capability reason states a record or page count without its basis; "
        "drop the current-tense count or record 'Measured YYYY-MM-DD' / 'at admission':\n  "
        + "\n  ".join(offenders)
    )


@pytest.mark.parametrize(
    "reason",
    [
        "All 205 records carry an ENVO term.",
        "The corpus holds 38,580 items without a PMID.",
        "Serves 490 pages from main.",
        "All six records are synthetic fixtures.",
    ],
)
def test_an_ungrounded_record_or_page_count_in_a_reason_is_caught(reason: str) -> None:
    assert _reason_has_ungrounded_record_or_page_count(reason), reason


@pytest.mark.parametrize(
    "reason",
    [
        "Measured 2026-11-04 (claw#729): the corpus holds 38,580 items.",
        "Serves tracked pages from main -- 2,956 files and 30.1 MB measured at admission (#230).",
        "Every curated record carries an ENVO term.",
        "Each file holds 1 record.",
        "Each file holds one record.",
    ],
)
def test_a_grounded_or_countless_reason_passes(reason: str) -> None:
    assert not _reason_has_ungrounded_record_or_page_count(reason), reason

