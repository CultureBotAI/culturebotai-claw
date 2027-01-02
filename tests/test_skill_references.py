"""Every reference in every skill points at something that exists.

Phase 4 item 4 of the standardization plan (#132). Skills are prose, so a path
that was renamed, a script that moved to another repository, or a sibling skill
that was deleted goes unnoticed until a reader follows the reference and lands
nowhere. Three such references were live when this was written:

  - `kg-microbe/mappings/unified_chemical_mappings.tsv.gz`, cited by two
    skills, replaced by an SSSOM product months earlier;
  - `kg-microbe/kg_microbe/transform_utils/metatraits/mappings/`, moved to
    `kg-microbe/mappings/canonical/`.

The tests below are mostly about what the checker must NOT claim. A checker
that reports every unresolvable path as broken is noise, and noise is how a
gate stops being read.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from kg_microbe_skills import (
    check,
    extract_references,
    format_report,
    skill_files,
)
from kg_microbe_skills.references import reference_root

ROOT = Path(__file__).resolve().parents[1]


def _skill(tmp_path: Path, name: str, body: str, frontmatter: str = "") -> Path:
    directory = tmp_path / ".claude" / "skills" / name
    directory.mkdir(parents=True)
    path = directory / "SKILL.md"
    path.write_text(f"---\nname: {name}\n{frontmatter}---\n" + body, encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# Extraction: what is and is not a reference
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "token",
    [
        "origin/main",  # a git ref
        "refs/heads/main",
        "www.ebi.ac.uk/chebi",  # a bare URL
        "https://example.org/a/b",
        "owner/repository",  # a shape, not a name
        "data/ingredients/unmapped/UNMAPPED_NNNN.yaml",
        "workspace/shards/sssom_review/shard_N.tsv",
        "organism/dataset/component",
        "organism/dataset/gene",
        "{package_path}/schema/history.yaml",
        "scripts/aggregate_*",  # a glob
        "--require-sources",
        "some words here",
    ],
)
def test_things_that_are_not_repository_paths_are_not_references(tmp_path, token):
    path = _skill(tmp_path, "s", f"See `{token}` for details.\n")
    assert [r.text for r in extract_references(path) if r.kind == "path"] == []


@pytest.mark.parametrize(
    "token",
    [
        "organism/dataset/component",
        "organism/dataset/gene",
    ],
)
def test_imodulondb_source_keys_in_shell_fences_are_not_references(tmp_path, token):
    path = _skill(
        tmp_path,
        "s",
        f"```bash\nkg-microbe-sources imodulondb get {token}\n```\n",
    )

    assert extract_references(path) == []


def test_a_repository_path_is_a_reference(tmp_path):
    path = _skill(tmp_path, "s", "Read `src/kg_microbe_fleet/fleet.yaml` first.\n")
    references = extract_references(path)
    assert [(r.kind, r.text) for r in references] == [
        ("path", "src/kg_microbe_fleet/fleet.yaml")
    ]
    assert references[0].line == 4


def test_a_backticked_slash_name_is_a_command_reference(tmp_path):
    path = _skill(tmp_path, "s", "Run `/curate` afterwards.\n")
    assert [(r.kind, r.text) for r in extract_references(path)] == [
        ("command", "/curate")
    ]


def test_an_unbackticked_slash_is_not_a_command_reference(tmp_path):
    """`/tmp`, `/api/search` and `/opt` all appear in these skills as prose."""
    path = _skill(tmp_path, "s", "Write to /tmp and call /api/search.\n")
    assert extract_references(path) == []


# --------------------------------------------------------------------------
# Verdicts
# --------------------------------------------------------------------------


def test_a_path_that_exists_in_claw_is_ok(tmp_path):
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf" / "a.yaml").write_text("{}", encoding="utf-8")
    _skill(tmp_path, "s", "Read `conf/a.yaml`.\n")

    findings = check(tmp_path)

    assert [f.verdict for f in findings] == ["ok"]


def test_a_workspace_path_is_an_output_not_a_missing_file(tmp_path):
    """Skills name the artifacts they write. workspace/ is gitignored runtime
    state, so asserting it exists would fail on every clean checkout."""
    _skill(tmp_path, "s", "Writes `workspace/reports/thing.tsv`.\n")

    findings = check(tmp_path)

    assert [f.verdict for f in findings] == ["output"]


@pytest.mark.parametrize(
    "path",
    [
        "reports/yaml_record_review",
        "reports/yaml_record_review/20260101T000000Z-record.md",
        "reports/yaml_category_review",
        "reports/yaml_category_review/20260101T000000Z-category.md",
    ],
)
def test_yaml_review_report_paths_are_outputs(tmp_path, path):
    _skill(tmp_path, "s", f"Writes `{path}`.\n")

    findings = check(tmp_path)

    assert [f.verdict for f in findings] == ["output"]


def test_an_unprefixed_path_found_only_downstream_is_ambiguous(tmp_path):
    other = tmp_path / "OtherMech"
    (other / "mappings").mkdir(parents=True)
    (other / "mappings" / "x.tsv").write_text("", encoding="utf-8")
    _skill(tmp_path, "s", "Read `mappings/x.tsv`.\n")

    finding = check(tmp_path, {"OtherMech": other})[0]

    assert finding.verdict == "ambiguous"
    assert "OtherMech" in finding.detail


def test_a_path_absent_everywhere_is_missing(tmp_path):
    other = tmp_path / "OtherMech"
    other.mkdir()
    _skill(tmp_path, "s", "Read `mappings/gone.tsv`.\n")

    assert check(tmp_path, {"OtherMech": other})[0].verdict == "missing"


def test_a_path_absent_from_claw_with_nothing_to_check_against_is_unverifiable(
    tmp_path,
):
    """The #161 rule: a partial answer must say it is partial. With no
    downstream checkout, `mappings/gone.tsv` cannot be called broken."""
    _skill(tmp_path, "s", "Read `mappings/gone.tsv`.\n")

    assert check(tmp_path)[0].verdict == "unverifiable"


def test_a_prefixed_path_is_judged_against_that_repository(tmp_path):
    other = tmp_path / "OtherMech"
    (other / "data").mkdir(parents=True)
    _skill(tmp_path, "s", "Read `OtherMech/data/gone.tsv`.\n")

    finding = check(tmp_path, {"OtherMech": other})[0]

    assert finding.verdict == "missing"
    assert finding.detail.startswith("not in OtherMech")


@pytest.mark.parametrize("layout", ["CommunityMech", "CommunityMech/CommunityMech"])
@pytest.mark.parametrize("tracked,expected", [
    ("reports/x.csv", "missing"),
    ("CommunityMech/reports/x.csv", "ok"),
])
def test_only_the_first_repository_prefix_selects_the_checkout(tmp_path, layout, tracked, expected):
    root = _repository(tmp_path / layout, {tracked: "x"})
    _skill(tmp_path, "s", "Read `CommunityMech/CommunityMech/reports/x.csv`.\n")

    assert check(tmp_path, {"CommunityMech": root})[0].verdict == expected


def test_a_bare_repeated_prefix_is_judged_not_assumed(tmp_path):
    """In a sibling layout `CultureMech/CultureMech` names a directory that
    does not exist, so it is missing; an earlier fix that called any bare
    repeated prefix "ok" hid exactly this (#845)."""
    mech = _repository(tmp_path / "CultureMech", {"README.md": "x"})
    _skill(tmp_path, "s", "Compare `CultureMech/CultureMech`.\n")

    assert check(tmp_path, {"CultureMech": mech})[0].verdict == "missing"


@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize("prefix", ["", "OtherMech/"])
def test_git_internal_state_is_output_not_missing(tmp_path, linked, prefix):
    def checkout(name):
        repo = _repository(tmp_path / name, {"README.md": "x"})
        if linked:
            worktree = tmp_path / f"{name}-linked"
            _git(repo, "worktree", "add", "--detach", str(worktree), "HEAD")
            assert (worktree / ".git").is_file()
            return worktree
        assert (repo / ".git").is_dir()
        return repo

    claw, other = checkout("claw"), checkout("OtherMech")
    untracked = (other if prefix else claw) / "data/local.yaml"
    untracked.parent.mkdir()
    untracked.write_text("fixture")
    _skill(claw, "s", f"Measure `{prefix}.git/objects/pack`. Read `{prefix}data/local.yaml`.\n")

    metadata, source = check(claw, {"OtherMech": other})
    assert (metadata.verdict, metadata.detail) == ("output", "git's own state under .git/, which git never tracks")
    assert source.verdict == "missing"


@pytest.mark.parametrize("text", [".github/gone.yaml", ".gitignore.d/gone", "OtherMech/.github/gone.yaml"])
def test_a_path_that_only_starts_with_dot_git_is_still_judged(tmp_path, text):
    """The exemption is the `.git` path segment, not the `.git` prefix (#839)."""
    other = _repository(tmp_path / "OtherMech", {"README.md": "x"})
    _skill(tmp_path, "s", f"Read `{text}`.\n")

    assert check(tmp_path, {"OtherMech": other})[0].verdict == "missing"


def test_an_unknown_repository_prefix_is_unverifiable_not_missing(tmp_path):
    _skill(tmp_path, "s", "Read `CultureBotHT/data/x.csv`.\n")

    finding = check(tmp_path, {}, repositories={"CultureMech"})[0]

    assert finding.verdict == "unverifiable"
    assert "CultureBotHT" in finding.detail


# --------------------------------------------------------------------------
# reference-root
# --------------------------------------------------------------------------


def test_a_declared_root_resolves_bare_paths(tmp_path):
    kgm = tmp_path / "kg-microbe"
    (kgm / "mappings").mkdir(parents=True)
    (kgm / "mappings" / "x.tsv").write_text("", encoding="utf-8")
    _skill(
        tmp_path, "s", "Read `mappings/x.tsv`.\n", frontmatter="reference-root: kg-microbe\n"
    )

    assert check(tmp_path, {"kg-microbe": kgm})[0].verdict == "ok"


def test_a_declared_root_does_not_stop_a_skill_citing_claw(tmp_path):
    """Every skill that declares one also cites claw's own files; claw is tried
    first, so the declaration only decides what claw does not answer."""
    kgm = tmp_path / "kg-microbe"
    kgm.mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "sync.py").write_text("", encoding="utf-8")
    _skill(
        tmp_path,
        "s",
        "Run `scripts/sync.py`.\n",
        frontmatter="reference-root: kg-microbe\n",
    )

    assert check(tmp_path, {"kg-microbe": kgm})[0].verdict == "ok"


def test_a_per_mech_declaration_is_satisfied_by_any_mech(tmp_path):
    """`scripts/.vendored_canon_ref` is one file in every Mech. Naming a single
    Mech would state something the skill does not mean."""
    one, two = tmp_path / "A", tmp_path / "B"
    (one / "scripts").mkdir(parents=True)
    (one / "scripts" / "pin").write_text("", encoding="utf-8")
    two.mkdir()
    _skill(tmp_path, "s", "Read `scripts/pin`.\n", frontmatter="reference-root: mech\n")

    assert check(tmp_path, {"A": one, "B": two})[0].verdict == "ok"


def test_a_per_mech_declaration_present_in_no_mech_is_missing(tmp_path):
    one = tmp_path / "A"
    one.mkdir()
    _skill(tmp_path, "s", "Read `scripts/pin`.\n", frontmatter="reference-root: mech\n")

    assert check(tmp_path, {"A": one})[0].verdict == "missing"


def test_an_undeclarable_reference_root_is_unverifiable(tmp_path):
    _skill(tmp_path, "s", "Read `x/y.tsv`.\n", frontmatter="reference-root: nowhere\n")

    finding = check(tmp_path, {"A": tmp_path / "A"}, repositories={"A"})[0]

    assert finding.verdict == "unverifiable"
    assert "nowhere" in finding.detail


def test_reference_root_is_absent_when_not_declared(tmp_path):
    path = _skill(tmp_path, "s", "body\n")
    assert reference_root(path) is None


# --------------------------------------------------------------------------
# Command references
# --------------------------------------------------------------------------


def test_a_command_reference_must_name_a_real_skill_or_command(tmp_path):
    _skill(tmp_path, "caller", "Run `/callee` then `/ghost`.\n")
    _skill(tmp_path, "callee", "body\n")

    verdicts = {f.reference.text: f.verdict for f in check(tmp_path)}

    assert verdicts == {"/callee": "ok", "/ghost": "missing"}


# --------------------------------------------------------------------------
# The repository's own skills
# --------------------------------------------------------------------------


def test_there_are_skills_to_check():
    """Guards everything below: an empty list would pass vacuously."""
    assert len(skill_files(ROOT)) >= 20


def test_no_skill_reference_is_broken_within_claw():
    """The offline half of the gate: references claw can resolve by itself.

    Downstream repositories are not checked out in CI, so this asserts only
    what one checkout can know -- which is exactly the distinction the
    unverifiable verdict exists to preserve.
    """
    findings = check(ROOT, {"culturebotai-claw": ROOT}, mech_labels=set())
    broken = [f for f in findings if f.verdict in ("missing", "ambiguous")]

    assert not broken, format_report(findings)


def test_publish_sssom_points_to_the_lock_checklist():
    heading = "Mandatory cross-repository mutation checklist"
    assert f"## {heading}" in (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    anchor = heading.lower().replace(" ", "-")
    skill = ROOT / ".claude/skills/publish-sssom/SKILL.md"
    assert f"](../../../AGENTS.md#{anchor})" in skill.read_text(encoding="utf-8")
    assert heading in (ROOT / "scripts/publish_sssom.py").read_text(encoding="utf-8")


def test_the_claw_gate_can_actually_fail(tmp_path):
    """Guards the test above. Run without claw as its own repository, a claw
    path that no longer exists came back `unverifiable` and the gate passed --
    the checker's whole purpose defeated in the configuration it runs in
    (#216)."""
    probe = tmp_path / "SKILL.md"
    probe.write_text(
        "---\nname: p\n---\nRun `src/kg_microbe_fleet/deleted.py`.\n",
        encoding="utf-8",
    )

    findings = check(ROOT, {"culturebotai-claw": ROOT}, files=[probe], mech_labels=set())

    assert [f.verdict for f in findings] == ["missing"], format_report(findings)


def test_the_report_lists_problems_and_only_counts_the_rest(tmp_path):
    _skill(tmp_path, "s", "Read `mappings/gone.tsv` and write `workspace/o.tsv`.\n")

    report = format_report(check(tmp_path, {"A": tmp_path}))

    assert "1 missing" in report and "1 output" in report
    assert "mappings/gone.tsv" in report
    assert "workspace/o.tsv" not in report


# --------------------------------------------------------------------------
# The CLI finds the checkout it is meant to check
# --------------------------------------------------------------------------


def test_the_claw_root_is_found_from_the_working_directory(tmp_path, monkeypatch):
    """Deriving it from `__file__` works only while the package runs from its
    source tree. Installed into site-packages -- which is what the CI step
    does -- `parents[2]` lands in the virtualenv and every skill vanishes at
    once, reported as a clean run over zero references."""
    from kg_microbe_skills.__main__ import find_claw_root

    (tmp_path / ".claude" / "skills").mkdir(parents=True)
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)

    assert find_claw_root() == tmp_path.resolve()


def test_no_checkout_is_a_refusal_not_an_empty_pass(tmp_path, monkeypatch):
    from kg_microbe_skills.__main__ import find_claw_root

    # This test declares an empty synthetic world. Host ancestors can have
    # real skills, so expose only directories inside that world to discovery.
    world = tmp_path.resolve()
    actual_is_dir = Path.is_dir

    def fixture_is_dir(path: Path) -> bool:
        return path.is_relative_to(world) and actual_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", fixture_is_dir)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="no .claude/skills directory"):
        find_claw_root(tmp_path)


def test_a_shell_block_in_a_repository_we_cannot_see_is_unverifiable(tmp_path):
    """`cd ../kg-microbe && python scripts/x.py` is correct in kg-microbe. With
    no kg-microbe checkout the checker cannot confirm it, and must say that
    rather than reporting it missing from claw."""
    _skill(tmp_path, "s", "```bash\ncd ../kg-microbe\npython scripts/x.py\n```\n")

    finding = check(tmp_path)[0]

    assert finding.verdict == "unverifiable"
    assert "kg-microbe" in finding.detail


# --------------------------------------------------------------------------
# #203: the same reference must get the same verdict on every machine
# --------------------------------------------------------------------------


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _repository(root: Path, tracked: dict[str, str], ignore: str = "") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    if ignore:
        (root / ".gitignore").write_text(ignore, encoding="utf-8")
        tracked = {**tracked, ".gitignore": ignore}
    for relative, content in tracked.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        _git(root, "add", "--", relative)
    if tracked:
        _git(root, "commit", "-qm", "seed")
    return root


def test_an_untracked_file_is_missing_even_though_it_is_right_there(tmp_path):
    """The #203 failure. `data/kgm` existed on one laptop and in no clone, so
    the checker passed locally and failed in CI on the same commit."""
    mech = _repository(tmp_path / "OtherMech", {"README.md": "x"})
    (mech / "data" / "kgm").mkdir(parents=True)
    (mech / "data" / "kgm" / "local.owl").write_text("x", encoding="utf-8")
    _skill(tmp_path, "s", "Left `OtherMech/data/kgm` alone.\n")

    finding = check(tmp_path, {"OtherMech": mech})[0]

    assert finding.verdict == "missing", "present locally is not present for a reader"
    assert "git neither tracks it nor declares it generated" in finding.detail


def test_a_gitignored_artifact_is_an_output_not_a_failure(tmp_path):
    """CommunityMech ignores `reports/*.csv`. A skill naming an artifact the
    repository itself declares generated is describing output, which is the
    workspace/ rule generalized instead of special-cased for claw."""
    mech = _repository(
        tmp_path / "OtherMech", {"README.md": "x"}, ignore="reports/*.csv\n"
    )
    _skill(tmp_path, "s", "Reads `OtherMech/reports/ingredient_mapping.csv`.\n")

    finding = check(tmp_path, {"OtherMech": mech})[0]

    assert finding.verdict == "output"
    assert "generated" in finding.detail


def test_a_tracked_file_is_ok_when_it_is_not_even_checked_out(tmp_path):
    """git answers for a path the working tree does not have, which is what
    makes the verdict the same in a sparse or partial clone."""
    mech = _repository(tmp_path / "OtherMech", {"mappings/x.tsv": "a"})
    (mech / "mappings" / "x.tsv").unlink()
    _skill(tmp_path, "s", "Read `OtherMech/mappings/x.tsv`.\n")

    assert check(tmp_path, {"OtherMech": mech})[0].verdict == "ok"


def test_a_directory_counts_as_tracked_when_it_holds_tracked_files(tmp_path):
    mech = _repository(tmp_path / "OtherMech", {"mappings/canonical/x.tsv": "a"})
    _skill(tmp_path, "s", "See `OtherMech/mappings/canonical`.\n")

    assert check(tmp_path, {"OtherMech": mech})[0].verdict == "ok"


def test_a_directory_that_is_not_a_checkout_falls_back_to_the_filesystem(tmp_path):
    """Tests and ad-hoc callers hand in plain directories; refusing them would
    make the library unusable outside a clone."""
    plain = tmp_path / "Plain"
    (plain / "data").mkdir(parents=True)
    (plain / "data" / "x.tsv").write_text("", encoding="utf-8")
    _skill(tmp_path, "s", "Read `Plain/data/x.tsv`.\n")

    assert check(tmp_path, {"Plain": plain})[0].verdict == "ok"


def test_the_cli_catches_a_deleted_claw_path_with_no_mech_checked_out(
    tmp_path, monkeypatch, capsys
):
    """#216, in the configuration CI actually runs.

    With Mech checkouts present, a claw path absent from claw already falls to
    `missing` because *some* repository was configured. With none -- which is
    every CI runner -- it fell to `unverifiable`, and the command exited 0.
    Claw answering for its own paths is what closes that, and it only shows
    when nothing else is resolvable, which is why this test unsets the roots.
    """
    from kg_microbe_skills.__main__ import main

    for variable in (
        "CULTUREMECH_ROOT",
        "MEDIAINGREDIENTMECH_ROOT",
        "COMMUNITYMECH_ROOT",
        "TRAITMECH_ROOT",
        "PROTEINTRAITSMECH_ROOT",
        "KGMICROBE_ROOT",
    ):
        monkeypatch.delenv(variable, raising=False)

    skill = tmp_path / ".claude" / "skills" / "probe"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: probe\n---\nRun `src/kg_microbe_fleet/deleted.py`.\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    assert main(["check"]) == 1, capsys.readouterr().out
    assert "MISSING" in capsys.readouterr().out


# --------------------------------------------------------------------------
# #202: shell code blocks
# --------------------------------------------------------------------------


def _block(tmp_path: Path, body: str, language: str = "bash") -> Path:
    return _skill(tmp_path, "s", f"```{language}\n{body}\n```\n")


def test_a_path_in_a_shell_block_is_a_reference(tmp_path):
    """The gap #202 recorded: command examples are where paths that moved hide,
    and the three dead references found when the checker landed were all in
    prose only because prose was all it read."""
    path = _block(tmp_path, "uv run python scripts/thing.py --flag")

    assert [r.text for r in extract_references(path)] == ["scripts/thing.py"]


@pytest.mark.parametrize("language", ["python", "json", "text", "markdown", "yaml"])
def test_only_shell_blocks_are_read(tmp_path, language):
    """A python or json block carries literal data; reading it with path rules
    would misread ratios, enums and dotted names wholesale."""
    path = _block(tmp_path, "scripts/thing.py", language=language)

    assert extract_references(path) == []


@pytest.mark.parametrize(
    "line",
    [
        "gh pr view 25842/-2246",  # a diff stat
        "echo CHEBI/NCIT",  # an ontology list
        "echo HIGH/MEDIUM/LOW",  # an enum
        "cat $AUDIT_DIR/fleet.tsv",  # a shell variable
        "python x.py --out reports/*.tsv",  # a glob
        "git diff origin/main",  # a git ref
        "curl https://example.org/a/b",
        "curl pubchem.ncbi.nlm.nih.gov/rest/pug",
        "cat references_cache/PMID_NNNN.md",  # a placeholder
        "# python scripts/commented_out.py",  # a comment
    ],
)
def test_shell_noise_is_not_a_reference(tmp_path, line):
    path = _block(tmp_path, line)

    assert extract_references(path) == []


def test_an_unbalanced_quote_skips_the_line_rather_than_guessing(tmp_path):
    path = _block(tmp_path, "echo 'unterminated scripts/thing.py")

    assert extract_references(path) == []


def test_a_cd_moves_the_paths_that_follow(tmp_path):
    """`cd ../kg-microbe && python scripts/x.py` was reported ambiguous against
    claw -- a reference that was right all along, which is how a checker
    teaches people to ignore it."""
    path = _block(
        tmp_path, "cd ../kg-microbe\npoetry run python scripts/consolidate.py"
    )
    references = extract_references(path)

    assert [r.text for r in references] == ["scripts/consolidate.py"]
    assert references[0].repository == "kg-microbe"


@pytest.mark.parametrize(
    "target", ["../kg-microbe", "kg-microbe", "/abs/path/to/kg-microbe"]
)
def test_a_cd_names_the_repository_however_it_is_written(tmp_path, target):
    path = _block(tmp_path, f"cd {target}\npython scripts/x.py")

    assert extract_references(path)[0].repository == "kg-microbe"


def test_a_cd_the_checker_cannot_resolve_leaves_the_block_where_it_was(tmp_path):
    path = _block(tmp_path, "cd $SOMEWHERE\npython scripts/x.py")

    assert extract_references(path)[0].repository is None


def test_each_block_starts_where_the_reader_started(tmp_path):
    """A `cd` in one block does not carry into the next: they are separate
    examples, and a reader runs them from wherever they are."""
    path = _skill(
        tmp_path,
        "s",
        "```bash\ncd ../kg-microbe\n```\n\ntext\n\n```bash\npython scripts/x.py\n```\n",
    )

    assert extract_references(path)[0].repository is None


def test_a_cd_repository_decides_where_the_path_is_looked_for(tmp_path):
    other = tmp_path / "kg-microbe"
    (other / "scripts").mkdir(parents=True)
    (other / "scripts" / "x.py").write_text("", encoding="utf-8")
    _block(tmp_path, "cd ../kg-microbe\npython scripts/x.py")

    findings = check(tmp_path, {"kg-microbe": other}, repositories={"kg-microbe"})

    assert [f.verdict for f in findings] == ["ok"]


def test_a_cd_through_an_environment_fallback_still_names_the_repository(tmp_path):
    """`cd "${KGMICROBE_ROOT:-../kg-microbe}"` is the portable form. Reading the
    fallback is what lets a command be portable and checkable at once --
    otherwise writing the better command silently loses the reference, which
    is a gate teaching the wrong lesson."""
    path = _block(tmp_path, 'cd "${KGMICROBE_ROOT:-../kg-microbe}"\npython scripts/x.py')

    assert extract_references(path)[0].repository == "kg-microbe"


def test_a_per_mech_path_absent_from_the_mechs_present_is_unverifiable(tmp_path):
    """#219. CI checks out three of five Mechs, so a path belonging to one of
    the other two was reported missing for no reason other than that Mech not
    being cloned. Absent from the Mechs that are here says nothing about the
    ones that are not."""
    one = tmp_path / "A"
    (one / "src").mkdir(parents=True)
    _skill(
        tmp_path, "s", "Read `src/traitmech/schema.yaml`.\n", frontmatter="reference-root: mech\n"
    )

    finding = check(tmp_path, {"A": one}, mech_labels={"A", "B"})[0]

    assert finding.verdict == "unverifiable"
    assert "B could not be checked" in finding.detail


def test_a_per_mech_path_absent_from_every_mech_is_still_missing(tmp_path):
    """The teeth survive: with all of them present, absent means absent."""
    one, two = tmp_path / "A", tmp_path / "B"
    one.mkdir()
    two.mkdir()
    _skill(tmp_path, "s", "Read `src/nope.yaml`.\n", frontmatter="reference-root: mech\n")

    finding = check(tmp_path, {"A": one, "B": two}, mech_labels={"A", "B"})[0]

    assert finding.verdict == "missing"
