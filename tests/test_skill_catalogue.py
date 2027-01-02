"""Every skill is declared, and an adapter can be rendered for each Mech.

#132 Phase 4, items 1-3. "General" was five names hardcoded inside
`tests/test_fleet_scoped_skills.py` -- invisible to anything else and drifting
silently as skills were added, which is the shape #131 is removing everywhere
else here.

The acceptance criteria this file pins:

  - one canonical general skill can be rendered for each applicable Mech; and
  - the rendered adapter passes the shared frontmatter and reference contracts.

Rendering is not installing. Writing an adapter into a Mech checkout is a
downstream mutation and goes through the cross-repository checklist, under
approval, as its own change (#180 is the same boundary for workflows).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from kg_microbe_fleet import load_fleet_manifest
from kg_microbe_fleet.roots import MechRootError, resolve_mech_root
from kg_microbe_skills.catalogue import (
    CANONICAL_DIR,
    SCOPES,
    CatalogueError,
    _present_skill_names,
    applicable_mechs,
    canonical_regions,
    canonical_text,
    load_canonical,
    load_catalogue,
    render_adapter,
    skill_placeholders,
)
from kg_microbe_skills.references import check, extract_references, format_report

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / ".claude" / "skills"


def _write_catalogue(tmp_path: Path, body: dict) -> Path:
    path = tmp_path / "skills.yaml"
    path.write_text(yaml.safe_dump(body), encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# The catalogue governs what is here, in both directions
# --------------------------------------------------------------------------


def test_every_skill_on_disk_is_declared():
    catalogue = load_catalogue()
    present = _present_skill_names(SKILLS_DIR)

    assert present == set(catalogue), (
        "the catalogue and .claude/skills must agree exactly; the hardcoded set "
        "this replaces went stale precisely because nothing checked"
    )


def test_a_pycache_only_leftover_directory_is_ignored(tmp_path):
    """Switching away from a branch that had a skill with a helper script leaves
    `.claude/skills/<name>/scripts/__pycache__/*.pyc` behind; git does not clean
    ignored bytecode, so `load_catalogue` must not mistake it for an undeclared
    skill (#1016)."""
    skills = tmp_path / "skills"
    (skills / "real").mkdir(parents=True)
    (skills / "real" / "SKILL.md").write_text("---\nname: real\n---\n", encoding="utf-8")
    pycache = skills / "retired-branch-skill" / "scripts" / "__pycache__"
    pycache.mkdir(parents=True)
    (pycache / "helper.cpython-313.pyc").write_bytes(b"0000")
    catalogue = _write_catalogue(
        tmp_path, {"version": 1, "skills": {"real": {"scope": "claw", "reason": "x"}}}
    )

    loaded = load_catalogue(catalogue, skills_dir=skills)
    assert set(loaded) == {"real"}


def test_an_undeclared_skill_is_an_error(tmp_path):
    skills = tmp_path / "skills"
    (skills / "orphan").mkdir(parents=True)
    catalogue = _write_catalogue(
        tmp_path, {"version": 1, "skills": {"other": {"scope": "claw", "reason": "x"}}}
    )

    with pytest.raises(CatalogueError, match="no catalogue entry"):
        load_catalogue(catalogue, skills_dir=skills)


def test_a_declaration_with_no_skill_is_an_error(tmp_path):
    skills = tmp_path / "skills"
    skills.mkdir()
    catalogue = _write_catalogue(
        tmp_path, {"version": 1, "skills": {"ghost": {"scope": "claw", "reason": "x"}}}
    )

    with pytest.raises(CatalogueError, match="no skill"):
        load_catalogue(catalogue, skills_dir=skills)


@pytest.mark.parametrize("scope", ["general", "", None, "mech"])
def test_an_unrecognised_scope_is_refused(tmp_path, scope):
    """`mech` was a scope until the catalogue separated governing what lives
    here from declaring what gets rendered; leaving it accepted would keep
    both meanings alive at once."""
    skills = tmp_path / "skills"
    (skills / "s").mkdir(parents=True)
    catalogue = _write_catalogue(
        tmp_path, {"version": 1, "skills": {"s": {"scope": scope, "reason": "x"}}}
    )

    with pytest.raises(CatalogueError, match="scope"):
        load_catalogue(catalogue, skills_dir=skills)


def test_a_scope_without_a_reason_is_refused(tmp_path):
    """A classification with no stated why is a guess the next reader cannot
    check, and cannot be revisited when the skill changes."""
    skills = tmp_path / "skills"
    (skills / "s").mkdir(parents=True)
    catalogue = _write_catalogue(
        tmp_path, {"version": 1, "skills": {"s": {"scope": "claw", "reason": "  "}}}
    )

    with pytest.raises(CatalogueError, match="reason"):
        load_catalogue(catalogue, skills_dir=skills)


def test_every_declared_scope_is_one_of_the_documented_ones():
    assert {entry.scope for entry in load_catalogue().values()} <= set(SCOPES)


def test_an_unknown_key_is_refused_rather_than_ignored(tmp_path):
    skills = tmp_path / "skills"
    (skills / "s").mkdir(parents=True)
    catalogue = _write_catalogue(
        tmp_path,
        {"version": 1, "skills": {"s": {"scope": "claw", "reason": "x", "typo": 1}}},
    )

    with pytest.raises(CatalogueError, match="unknown keys"):
        load_catalogue(catalogue, skills_dir=skills)


# --------------------------------------------------------------------------
# Canonical templates
# --------------------------------------------------------------------------


def test_templates_and_declarations_agree():
    canonical = load_canonical()
    present = {p.stem for p in CANONICAL_DIR.glob("*.md")}

    assert present == set(canonical)


def test_a_canonical_skill_must_name_a_capability(tmp_path):
    """The applicable set comes from the manifest. A list written here would be
    wrong the moment a Mech gained or lost the capability."""
    directory = tmp_path / "canonical"
    directory.mkdir()
    (directory / "s.md").write_text("body", encoding="utf-8")
    catalogue = _write_catalogue(
        tmp_path, {"version": 1, "skills": {}, "canonical": {"s": {"reason": "x"}}}
    )

    with pytest.raises(CatalogueError, match="capability"):
        load_canonical(catalogue, canonical_dir=directory)


def test_a_declared_template_that_does_not_exist_is_an_error(tmp_path):
    directory = tmp_path / "canonical"
    directory.mkdir()
    catalogue = _write_catalogue(
        tmp_path,
        {
            "version": 1,
            "skills": {},
            "canonical": {"s": {"capability": "testing", "reason": "x"}},
        },
    )

    with pytest.raises(CatalogueError, match="no template"):
        load_canonical(catalogue, canonical_dir=directory)


def test_the_applicable_mechs_come_from_the_manifest():
    manifest = load_fleet_manifest()
    for skill in load_canonical().values():
        assert applicable_mechs(skill) == sorted(
            manifest.with_capability(skill.capability)
        )


def test_review_eligibility_is_independent_of_scientific_curation():
    canonical = load_canonical()
    manifest = load_fleet_manifest()
    assert canonical["review-yaml-record"].capability == "record_review"
    assert canonical["review-yaml-category"].capability == "record_review"
    assert canonical["curate-yaml-record"].capability == "curation_history"
    eligible = set(manifest.with_capability("record_review"))
    assert set(applicable_mechs(canonical["review-yaml-record"])) == eligible
    assert eligible == set(manifest.mechs) - {"edgemech", "cofactormech", "assaymech", "rnatraitsmech", "gapmech", "scaleupmech"}
    for key in ("edgemech", "cofactormech", "assaymech", "rnatraitsmech", "gapmech", "scaleupmech"):
        assert not manifest.mechs[key].supports("record_review")
        assert key not in eligible
        for name in ("review-yaml-record", "review-yaml-category", "curate-yaml-record"):
            assert key not in applicable_mechs(canonical[name])
    assert "pathwaymech" in applicable_mechs(canonical["curate-yaml-record"])
    assert "pathwaymech" in applicable_mechs(canonical["review-yaml-record"])
    for key in ("aimech", "cmmmech", "naturalproductmech"):
        assert not manifest.mechs[key].supports("curation_history")
        assert key in applicable_mechs(canonical["review-yaml-record"])


# --------------------------------------------------------------------------
# Rendering — the Phase 4 acceptance criteria
# --------------------------------------------------------------------------


def _rendered() -> list[tuple[str, str, str]]:
    out = []
    for name, skill in load_canonical().items():
        text = canonical_text(name)
        for mech in applicable_mechs(skill):
            out.append((name, mech, render_adapter(text, mech)))
    return out


# The adapter is the third element and is a whole document; letting pytest
# derive an id from it puts the entire skill into every failure line.
_CASES = [pytest.param(*case, id=f"{case[0]}-{case[1]}") for case in _rendered()]


@pytest.mark.parametrize("skill", ["review-open-issues", "evolve-mech-workflow"])
def test_aimech_adapters_describe_both_record_families(skill):
    adapter = render_adapter(canonical_text(skill), "aimech")
    assert "`data/aio/*.yaml`, `data/curated/*.yaml`" in adapter
    assert "`src/aimech/schema/aimech.yaml`, `src/aimech/schema/curated_concept.yaml`" in adapter


def test_there_is_something_to_render():
    """Guards every parametrization below: an empty list would pass silently."""
    assert len(_rendered()) >= 5


@pytest.mark.parametrize(("name", "mech", "adapter"), _CASES)
def test_an_adapter_renders_for_each_applicable_mech(name, mech, adapter):
    assert "{{" not in adapter and "}}" not in adapter, (
        f"{name} for {mech} still carries a placeholder; an adapter shipped "
        f"with a literal {{{{ }}}} reads as a rendering that worked"
    )


@pytest.mark.parametrize(("name", "mech", "adapter"), _CASES)
def test_a_rendered_adapter_carries_loadable_frontmatter(name, mech, adapter):
    """The same contract the fleet vendors as `test_skill_frontmatter.py`: a
    description with an unquoted `: ` or a `|` in a flow sequence loads as
    something else entirely, and only whatever reads the file finds out."""
    match = re.match(r"\A---\n(.*?)\n---\n", adapter, re.DOTALL)
    assert match, f"{name} for {mech} has no frontmatter block"

    frontmatter = yaml.safe_load(match.group(1))
    assert isinstance(frontmatter, dict)
    assert frontmatter["name"] == name
    assert isinstance(frontmatter["description"], str)
    assert frontmatter["description"].strip()


@pytest.mark.parametrize(("name", "mech", "adapter"), _CASES)
def test_a_rendered_adapter_names_the_mech_it_was_rendered_for(name, mech, adapter):
    """A template that rendered but mentioned no Mech would pass every other
    check here while being identical for all five."""
    manifest = load_fleet_manifest()
    assert manifest.mechs[mech].github in adapter


@pytest.mark.parametrize(("name", "mech", "adapter"), _CASES)
def test_a_rendered_adapter_has_no_broken_reference(tmp_path, name, mech, adapter):
    """The other Phase 4 acceptance criterion, run through the real checker.

    An adapter's bare paths are the MECH's -- `src/traitmech`, its schema, its
    corpus -- so it has to be checked against that checkout. Checked against
    claw with no downstream root, every one of them comes back `unverifiable`
    and the test cannot fail: written that way first, it passed with a
    deliberately broken `src/definitely_not_here/nope.py` in the template.

    Without the checkout this genuinely cannot be answered, so it skips with
    the reason rather than passing quietly.
    """
    try:
        mech_root = resolve_mech_root(mech, claw_root=ROOT)
    except MechRootError as exc:
        pytest.skip(f"needs a {mech} checkout to resolve its paths: {exc}")

    written = tmp_path / "SKILL.md"
    written.write_text(adapter, encoding="utf-8")

    findings = check(mech_root, {mech: mech_root}, files=[written], mech_labels={mech})
    broken = [f for f in findings if f.verdict in ("missing", "ambiguous")]

    assert not broken, format_report(findings)


def test_review_yaml_record_keeps_generated_records_read_only():
    text = canonical_text("review-yaml-record")

    assert "Review only maintained YAML records" not in text
    assert "For a generated record, identify the maintained table" in text
    assert "owns a future fix" in text
    assert "docs/record-review-profile.md" in text


def test_review_yaml_record_selects_documented_validators():
    text = canonical_text("review-yaml-record")

    assert "`justfile`" in text
    assert "Do not invent a focused validator" in text
    assert "narrowest documented validator" in text


def test_review_yaml_record_guides_imodulondb_structured_checks():
    text = canonical_text("review-yaml-record")

    assert "`<kg-microbe-sources>` means either an installed" in text
    assert "uv run --project <claw-root> kg-microbe-sources" in text
    assert "structured adapter as unavailable" in text
    assert "<kg-microbe-sources> imodulondb datasets" in text
    assert "<kg-microbe-sources> imodulondb search --organism <organism>" in text
    assert "<kg-microbe-sources> imodulondb summarize --organism <organism>" in text
    assert "organism/dataset/component" in text
    assert "not direct proof of a phenotype" in text
    assert "absence from iModulonDB" in text
    assert "negative evidence" in text


@pytest.mark.parametrize("name", ["review-yaml-record", "review-yaml-category"])
def test_review_templates_route_output_to_the_shared_contract(name):
    text = canonical_text(name)
    assert "docs/record-reviews.md" in text
    assert "schema/record_review.yaml" in text
    assert "scripts/record_review.py inspect --targets" in text
    assert "save --content <completed-review.yaml>" in text
    assert "reviews/structured/<YYYYMMDDTHHMMSSZ>-<slug>/review.yaml" in text
    assert "previous_occurrences" in text
    assert "reports/yaml_record_review/" not in text
    assert "reports/yaml_category_review/" not in text
    assert "session-only prose is not a saved review" in text


def test_review_yaml_category_resolves_cohorts_before_reporting():
    text = canonical_text("review-yaml-category")

    assert "Resolve at least one bounded, coherent target category" in text
    assert "Record the selection rule for each cohort" in text
    assert "Do not write a" in text
    assert "report for an ambiguous or unbounded set" in text
    assert "Do not create a report for an unresolved ambiguous target" in text


def test_review_yaml_category_has_lump_and_split_boundary_review():
    text = canonical_text("review-yaml-category")

    assert "lump them before reviewing" in text
    assert "split it into coherent cohorts" in text
    assert "lump/split/retain/defer" in text
    assert "Preserve legitimate variants" in text
    assert "duplicates" in text
    assert "over-broad groups" in text


def test_review_yaml_category_guides_imodulondb_structured_checks():
    text = canonical_text("review-yaml-category")

    assert "`<kg-microbe-sources>` means either an installed" in text
    assert "uv run --project <claw-root> kg-microbe-sources" in text
    assert "structured adapter as unavailable" in text
    assert "<kg-microbe-sources> imodulondb datasets" in text
    assert "<kg-microbe-sources> imodulondb search --organism <organism>" in text
    assert "<kg-microbe-sources> imodulondb summarize --organism <organism>" in text
    assert "Evidence Patterns" in text
    assert "cohort boundary" in text
    assert "not direct proof of a phenotype" in text


def test_category_output_retains_sample_scope_and_boundaries():
    text = canonical_text("review-yaml-category")
    assert "Use `kind: category`" in text
    assert "enumerate reviewed members, population and selection" in text
    assert "Sampled" in text and "uninspected remainder" in text


def test_curate_yaml_record_evidence_standard_includes_shared_fleet_rules():
    """#352: `curate-yaml-record`'s `evidence-standard` region must carry the
    three rules shared across the deployed Mech copies (snippet/abstract
    consistency, no self-citation, and in-vitro/assay-context boundary)."""
    regions = canonical_regions(canonical_text("curate-yaml-record"))
    evidence = regions["evidence-standard"]
    assert "Snippet and source must agree" in evidence
    assert "No self-citation" in evidence
    assert "In-vitro and assay-context boundary" in evidence


def test_mech_standard_and_onboarding_describe_agents_md_convention():
    """#676: `MECH_STANDARD`, `onboard-mech`, and review templates name
    `AGENTS.md` as the primary Mech instruction file with `CLAUDE.md` symlink
    and the `O_NOFOLLOW` skill directory rule."""
    standard = (ROOT / "docs" / "guides" / "MECH_STANDARD.md").read_text(
        encoding="utf-8"
    )
    onboard = (ROOT / ".claude" / "skills" / "onboard-mech" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "AGENTS.md" in standard and "O_NOFOLLOW" in standard
    assert "AGENTS.md" in onboard and "O_NOFOLLOW" in onboard
    assert "`AGENTS.md`" in canonical_text("review-yaml-record")
    assert "`AGENTS.md`" in canonical_text("review-yaml-category")



def test_the_adapter_reference_check_is_not_vacuous():
    """Guards the test above. A skill file with a path that exists in no
    repository must be reported broken; if it is not, that test is checking
    nothing and would pass any adapter."""
    try:
        mech_root = resolve_mech_root("traitmech", claw_root=ROOT)
    except MechRootError as exc:
        pytest.skip(f"needs a TraitMech checkout: {exc}")

    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "SKILL.md"
        probe.write_text(
            "---\nname: probe\n---\nRead `src/definitely_not_here/nope.py`.\n",
            encoding="utf-8",
        )
        findings = check(
            mech_root, {"traitmech": mech_root}, files=[probe], mech_labels={"traitmech"}
        )

    assert [f.verdict for f in findings] == ["missing"], format_report(findings)


def test_an_unknown_placeholder_refuses_rather_than_rendering_it_literally():
    with pytest.raises(CatalogueError, match="no manifest value"):
        render_adapter("uses {{ nonexistent }}", "traitmech")


def test_an_unknown_mech_is_refused():
    with pytest.raises(CatalogueError, match="unknown Mech"):
        render_adapter("body", "notamech")


def test_every_placeholder_the_templates_use_is_fillable():
    """A placeholder nothing can fill would only surface when someone rendered
    that template for that Mech."""
    for name in load_canonical():
        text = canonical_text(name)
        assert skill_placeholders(text), f"{name} has no placeholders; is it canonical?"
        render_adapter(text, "traitmech")


def test_the_template_is_not_mistaken_for_a_skill():
    """Templates live outside .claude/skills precisely because a file full of
    `{{ }}` is not a runnable skill."""
    assert not (SKILLS_DIR / "review-open-issues" / "SKILL.md").read_text(
        encoding="utf-8"
    ).count("{{")
    assert extract_references(CANONICAL_DIR / "review-open-issues.md") is not None


# --------------------------------------------------------------------------
# The CLI, and the packaging it depends on
# --------------------------------------------------------------------------


def test_the_catalogue_command_lists_every_skill_and_what_renders(capsys):
    from kg_microbe_skills.__main__ import main

    assert main(["catalogue"]) == 0

    out = capsys.readouterr().out
    for name in load_catalogue():
        assert name in out, f"{name} is missing from the listing"
    for name, skill in load_canonical().items():
        assert name in out and skill.capability in out
        for mech in applicable_mechs(skill):
            assert mech in out


def test_the_render_command_prints_an_adapter(capsys):
    from kg_microbe_skills.__main__ import main

    assert main(["render", "--skill", "review-open-issues", "--mech", "traitmech"]) == 0

    out = capsys.readouterr().out
    assert "CultureBotAI/TraitMech" in out
    assert "{{" not in out


def test_the_render_command_refuses_an_unknown_mech(capsys):
    from kg_microbe_skills.__main__ import main

    assert main(["render", "--skill", "review-open-issues", "--mech", "nope"]) == 1
    assert "unknown Mech" in capsys.readouterr().err


def test_the_render_command_refuses_without_both_arguments(capsys):
    """A nonzero exit, not a printed complaint: a CLI that reports failure only
    on stdout passes every caller that checks the status code."""
    from kg_microbe_skills.__main__ import main

    assert main(["render", "--skill", "review-open-issues"]) == 2
    assert "needs --skill and --mech" in capsys.readouterr().err


def test_installed_check_validates_discovered_skills(tmp_path, monkeypatch, capsys):
    from kg_microbe_skills import __main__ as cli
    from kg_microbe_skills import catalogue

    checkout = tmp_path / "checkout"
    skills = checkout / ".claude" / "skills"
    declared = skills / "declared"
    declared.mkdir(parents=True)
    (declared / "SKILL.md").write_text("---\nname: declared\n---\nA skill.\n")
    wheel = tmp_path / "wheel/site-packages/kg_microbe_skills"
    wheel.mkdir(parents=True)
    monkeypatch.setattr(catalogue, "__file__", str(wheel / "catalogue.py"))
    path = _write_catalogue(wheel, {"skills": {"declared": {"scope": "claw", "reason": "local"}}})
    monkeypatch.setattr(catalogue, "CATALOGUE_PATH", path)
    monkeypatch.setattr(cli, "_downstream", lambda root: ({}, [], set(), set()))
    monkeypatch.chdir(declared)
    assert cli.main(["check"]) == 0
    capsys.readouterr()
    extra = skills / "undeclared"
    extra.mkdir()
    (extra / "SKILL.md").write_text("---\nname: undeclared\n---\nAnother skill.\n")
    assert cli.main(["check"]) == 1
    assert "no catalogue entry: undeclared" in capsys.readouterr().err


def test_catalogue_and_render_work_without_a_checkout(tmp_path, monkeypatch):
    """They read packaged data. Requiring `.claude/skills` to be somewhere above
    the working directory would make them unusable from an installed wheel,
    which is the same defect #201's canary found in `check`."""
    from kg_microbe_skills.__main__ import main

    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0
    assert main(["catalogue"]) == 0
    assert main(["render", "--skill", "review-open-issues", "--mech", "traitmech"]) == 0


def test_the_catalogue_and_templates_are_declared_as_package_data():
    """They are read at runtime, so a wheel without them imports fine and
    renders nothing -- the failure appears only where the package is installed
    rather than run from a checkout."""
    import tomllib

    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package_data = declared["tool"]["setuptools"]["package-data"]

    assert set(package_data["kg_microbe_skills"]) == {
        "skills.yaml",
        "canonical/*.md",
        "template_baseline.json",
    }

# --------------------------------------------------------------------------
# #293: a skill can be partly canonical. claw owns the marked regions; the
# rest of the adapter is the Mech's and rendering never touches it.

TEMPLATE = """---
name: next-tasks
---
<!-- canonical:begin workflow -->
Reconcile the backlog for {{ display_name }} against `{{ github }}`.
<!-- canonical:end workflow -->

## Traps
"""

ADAPTER = """---
name: next-tasks
---
<!-- canonical:begin workflow -->
An older shared workflow.
<!-- canonical:end workflow -->

## Traps
Two data surfaces: `data/merge_yaml/**` and `data/normalized_yaml/**`. A fix to
one is not applied to the other -- PR #98 corrected 1,617 records and #99 was
needed for the other 1,628.
"""


def test_the_managed_region_is_replaced_and_the_rest_is_not():
    """The whole point. A template of only manifest values would strip the trap
    below, which is the reason anyone reads that skill."""
    out = render_adapter(TEMPLATE, "culturemech", existing=ADAPTER)

    assert "Reconcile the backlog for CultureMech" in out
    assert "An older shared workflow" not in out
    assert "PR #98 corrected 1,617 records" in out, "the Mech's own knowledge was lost"


def test_rendering_without_an_existing_adapter_emits_the_whole_template():
    out = render_adapter(TEMPLATE, "culturemech")

    assert "Reconcile the backlog for CultureMech" in out
    assert "PR #98" not in out


def test_a_region_the_adapter_has_never_seen_is_refused():
    """A template that grew a region cannot be applied without a human deciding
    where it goes: splicing it in silently would put shared text at whatever
    position the file happens to allow."""
    grown = TEMPLATE.replace(
        "## Traps",
        "<!-- canonical:begin reporting -->\nNew shared section.\n"
        "<!-- canonical:end reporting -->\n\n## Traps",
    )

    with pytest.raises(CatalogueError, match="absent from the adapter: reporting"):
        render_adapter(grown, "culturemech", existing=ADAPTER)


def test_a_region_the_template_dropped_is_refused():
    """Otherwise the adapter keeps shared text nobody owns any more."""
    stale = ADAPTER.replace(
        "## Traps",
        "<!-- canonical:begin retired -->\nText the template no longer has.\n"
        "<!-- canonical:end retired -->\n\n## Traps",
    )

    with pytest.raises(CatalogueError, match="absent from the template: retired"):
        render_adapter(TEMPLATE, "culturemech", existing=stale)


def test_a_template_with_no_regions_refuses_to_splice():
    """Splicing nothing would return the adapter unchanged and report success."""
    with pytest.raises(CatalogueError, match="declares no canonical:begin"):
        render_adapter("# plain\n{{ display_name }}\n", "culturemech", existing=ADAPTER)


def test_an_unbalanced_marker_is_caught_rather_than_dropped():
    """An end marker whose name does not match its begin leaves the region
    unmatched. Comparing name sets is what turns that into an error instead of
    a silently unmanaged block."""
    broken = TEMPLATE.replace("canonical:end workflow", "canonical:end wrokflow")

    with pytest.raises(CatalogueError):
        render_adapter(broken, "culturemech", existing=ADAPTER)


def test_placeholders_inside_a_region_are_still_filled():
    out = render_adapter(TEMPLATE, "traitmech", existing=ADAPTER)

    assert "TraitMech" in out and "CultureBotAI/TraitMech" in out
    assert "{{" not in out


def test_a_repeated_region_name_is_refused():
    """Keyed by name, a second region with the same name overwrites the first,
    and splicing then updates one copy and leaves the other stale -- a file
    that looks managed and is half managed. Found reviewing #294; before the
    fix this rendered an adapter whose first block still read `old one`.
    """
    twice = (
        "<!-- canonical:begin s -->\nA\n<!-- canonical:end s -->\n"
        "<!-- canonical:begin s -->\nB\n<!-- canonical:end s -->\n"
    )

    with pytest.raises(CatalogueError, match="declared more than once"):
        canonical_regions(twice)

    with pytest.raises(CatalogueError, match="declared more than once"):
        render_adapter(twice, "culturemech", existing=twice)


def test_an_adapter_that_has_never_adopted_is_told_how_to():
    """First adoption and later drift are different situations wanting
    different advice, and the message said only "absent from the adapter".

    There is deliberately no automatic adoption: inserting markers means
    deciding which of a Mech's prose is the shared skeleton, and a matcher
    guessing that would reclassify local knowledge as claw's -- the loss this
    mechanism exists to prevent.
    """
    template = "<!-- canonical:begin w -->\nshared\n<!-- canonical:end w -->\n"
    unmarked = "# next-tasks\n\nCultureMech's own traps, never marked up.\n"

    with pytest.raises(CatalogueError, match="has not adopted the canonical skill yet"):
        render_adapter(template, "culturemech", existing=unmarked)


def test_a_drifted_adapter_is_not_told_it_never_adopted():
    """An adapter that carries some regions has adopted; it has drifted. The
    adoption hint would be actively wrong advice there."""
    template = (
        "<!-- canonical:begin w -->\nshared\n<!-- canonical:end w -->\n"
        "<!-- canonical:begin r -->\nnew section\n<!-- canonical:end r -->\n"
    )
    adopted = "<!-- canonical:begin w -->\nold\n<!-- canonical:end w -->\nlocal\n"

    with pytest.raises(CatalogueError) as caught:
        render_adapter(template, "culturemech", existing=adopted)

    assert "absent from the adapter: r" in str(caught.value)
    assert "has not adopted" not in str(caught.value)


# --------------------------------------------------------------------------
# #293 / Phase 4: next-tasks is the first PARTLY canonical skill.

NEXT_TASKS_DRIFTED = """---
name: next-tasks
---
# Next Tasks (backlog assessment + maintenance)

## What it does

CommunityMech's own framing, which no other Mech has.

### Step 1 — Reconcile

<!-- canonical:begin reconcile-commands -->
```bash
# Read the backlog, then check it against what shipped.
sed -n '1,400p' NEXT_TASKS.md
```
<!-- canonical:end reconcile-commands -->

Traps that only bite here: the KGX export is generated, so a glob over it
matches nothing in a fresh checkout (#686).

## Conventions this skill enforces

<!-- canonical:begin conventions -->
- **Honest classification**: don't hide upstream-blocked items either — they
  explain gaps.
<!-- canonical:end conventions -->

## Related files
"""


def test_next_tasks_is_declared_canonical():
    assert "next-tasks" in load_canonical()


def test_the_canonical_next_tasks_marks_only_what_is_shared():
    """Four of the five Mechs carrying this skill have byte-identical reconcile
    commands and convention bullets. Everything else -- the traps, the CI
    gates, what to use instead -- is per-Mech and must stay outside the
    regions, or unifying the skill would delete the reason to read it."""
    text = canonical_text("next-tasks")

    assert set(canonical_regions(text)) == {"reconcile-commands", "conventions"}


def test_splicing_updates_the_regions_and_leaves_everything_else(tmp_path):
    """Driven by an adapter whose regions have DRIFTED from the canonical, not
    one that already matches.

    TraitMech's real file is byte-identical to the canonical in both regions,
    so splicing into it is a no-op -- and a no-op proves nothing about whether
    the regions would update. The fixture below carries CommunityMech's actual
    drift: an extra comment in the command block and a reworded bullet.
    """
    out = render_adapter(
        canonical_text("next-tasks"), "communitymech", existing=NEXT_TASKS_DRIFTED
    )

    # The regions converge on the canonical.
    assert "# Read the backlog, then check it against what shipped." not in out
    assert "they\n  explain gaps" not in out
    assert "git log --oneline -20" in out

    # Everything outside them is untouched.
    assert "CommunityMech's own framing, which no other Mech has." in out
    assert "a glob over it\nmatches nothing in a fresh checkout (#686)" in out
    assert "## What it does" in out
    assert "{{" not in out


def test_metpo_proposal_is_canonical_and_covers_proposing_mechs():
    """#385, #386: `metpo-proposal` is declared canonical in claw, targets
    Mechs with `metpo_proposal` enabled (`traitmech`, `communitymech`), and
    governs the five-file cohort contract, ID coordination, and updating rules."""
    canonical = load_canonical()
    assert "metpo-proposal" in canonical
    skill = canonical["metpo-proposal"]
    assert skill.capability == "metpo_proposal"
    assert applicable_mechs(skill) == ["communitymech", "traitmech"]
    text = canonical_text("metpo-proposal")
    assert set(canonical_regions(text)) == {
        "contract",
        "id-coordination",
        "updating-proposals",
    }
    assert "https://w3id.org/metpo/" in text
    assert "<claw-root>/scripts/fleet_metpo_aggregate.py" in text
