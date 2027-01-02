"""Check the Mech standard's local claims and exercise its survey on small repositories."""

from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from kg_microbe_fleet import load_fleet_manifest
from scripts.check_mech_standard_counts import DERIVED_FROM, main

ROOT = Path(__file__).resolve().parents[1]
STANDARD = ROOT / "docs/guides/MECH_STANDARD.md"

EXCLUDED = ("AntibioticMech", "CellStructureMech")

# A bare N/M. Section references like "1.3/1.4" are not fractions, so a digit
# adjacent to a dot on either side disqualifies the match -- found by this
# guard's own first run, which read "so 1.3/1.4" as three-out-of-one.
_FRACTION = re.compile(r"(?<![\d.])(\d+)/(\d+)(?![\d.])")


def _text() -> str:
    return STANDARD.read_text(encoding="utf-8")


def test_the_standard_names_the_mechs_it_was_derived_from():
    """A count over an unnamed set cannot be rechecked by anyone."""
    opening = _text().split("---", 1)[0]

    missing = [name for name in DERIVED_FROM if name not in opening]
    assert not missing, f"the derivation set is not named up front: {missing}"


def test_the_excluded_mechs_are_named_and_stay_excluded():
    """Letting the repositories under judgement vote would make it circular,
    and that exclusion is only honest while it is stated."""
    opening = _text().split("---", 1)[0]

    for name in EXCLUDED:
        assert name in opening, f"{name} is excluded but the document never says so"
    assert "exclude" in opening.lower()


def test_every_fraction_is_out_of_the_derivation_size():
    """`5/5` is the argument for a Tier 1 requirement. A denominator that does
    not match the set it was measured over makes the claim unreadable -- and
    when the fleet grew to six, `5/5` became ambiguous rather than wrong, which
    is worse: nothing looks broken."""
    size = len(DERIVED_FROM)
    wrong = []
    for line_number, line in enumerate(_text().splitlines(), start=1):
        for numerator, denominator in _FRACTION.findall(line):
            fraction = f"{numerator}/{denominator}"
            if int(denominator) != size:
                wrong.append(f"{line_number}: {fraction}")
            elif int(numerator) > int(denominator):
                wrong.append(f"{line_number}: {numerator}/{denominator} exceeds the set")
    assert not wrong, (
        f"every count is over the {size} Mechs the standard was derived from; "
        f"these are not: {wrong}"
    )


def test_the_document_states_how_to_read_a_count():
    body = _text()
    assert "`5/5` means" in body and "evidence, not an argument" in body


@pytest.mark.parametrize("display_name", DERIVED_FROM)
def test_tier_1_12_membership_holds_for_each_derivation_mech(display_name):
    """Tier 1.12 claims 5/5 for manifest membership and consumer registration.

    Unlike the file counts, this claim's evidence is in claw, so it can be
    checked rather than trusted. It is also the row the document itself calls
    the sharpest thing it has to say, after admitting a Mech turned main red.
    """
    manifest = load_fleet_manifest()
    key = display_name.lower()
    assert key in manifest.mechs, f"{display_name} is not a fleet manifest member"

    registry = json.loads(
        (ROOT / "src/kg_microbe_governance/vendored_artifacts.json").read_text(
            encoding="utf-8"
        )
    )
    assert key in registry["consumers"], (
        f"{display_name} is not a registered vendored consumer, so Tier 1.12's "
        f"count no longer holds"
    )


def test_the_standard_records_that_its_counts_rot():
    """The footer's re-check date is the one thing standing between a reader and
    a number nobody has looked at since it was written."""
    body = _text()
    assert re.search(r"re-?check", body, re.IGNORECASE), (
        "the standard no longer says its counts were re-checked, which is the "
        "only signal a reader has about their age (#278)"
    )


def _survey():
    # Compare dated prose with the recorded trees, never with a moving checkout.
    with STANDARD.with_name("mech_standard_20260831.tsv").open(encoding="utf-8") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    assert [row["repository"] for row in rows] == list(DERIVED_FROM)
    assert all(re.fullmatch("[0-9a-f]{40}", row["revision"]) for row in rows)
    return rows


def test_dated_workflow_and_skill_counts():
    rows = _survey()
    body = " ".join(_text().split())
    counts = [len(row["workflows"].split(",")) for row in rows]
    disabled = sum(int(row["persist_false_workflows"]) for row in rows)
    skills = [int(row["skill_files"]) for row in rows]
    assert f"**{disabled} of {sum(counts)} workflows" in body
    assert f", {min(skills)}–{max(skills)} skill files each" in body
    assert f" {min(counts)}–{max(counts)} workflow files" in body


def test_vendored_job_and_pages_counts():
    rows = _survey()
    body = _text()
    dedicated = sum(row["vendored_job"] == "vendored-sync.yaml" for row in rows)
    deployments = sum(bool(row["pages_deploy"]) for row in rows)
    for row in rows:
        assert row["vendored_job"] in row["workflows"].split(",")
        if row["pages_deploy"]:
            assert row["pages_deploy"] in row["workflows"].split(",")
        if row["vendored_job"] != "vendored-sync.yaml":
            assert f'`{row["vendored_job"]}`' in body
    assert f"`vendored-sync.yaml` | {dedicated}/{len(rows)} |" in body
    assert f"`actions/deploy-pages` | {deployments}/{len(rows)} |" in body


def test_dated_schema_recipe_and_validation_claims():
    rows = _survey()
    body = _text()
    workflows = [set(row["workflows"].split(",")) for row in rows]
    common = set.intersection(*workflows)
    assert common == {"validate-strict.yaml"}
    assert "`validate-strict.yaml` is the **only** workflow filename" in body
    for recipe, section in (("default", "1.6"), ("new-history", "1.5")):
        count = sum(recipe in row["recipes"].split(",") for row in rows)
        line = next(line for line in body.splitlines() if line.startswith(f"| {section} |"))
        assert f"`{recipe}`" in line and f"| {count}/{len(rows)}" in line
    for schema, key in (("mech_shared", "shared_md5"), ("history", "history_md5")):
        (digest,) = {row[key] for row in rows}
        line = next(line for line in body.splitlines() if f"`schema/{schema}.yaml`" in line)
        assert f"{len(rows)}/{len(rows)}, md5 `{digest[:8]}…`" in line


def _publish(root):
    """Create a local origin/main revision without a remote or a push."""
    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args], text=True).strip()

    git("add", ".")
    revision = git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                   "commit-tree", git("write-tree"), "-m", root.name)
    git("update-ref", "refs/remotes/origin/main", revision)
    return revision


@pytest.fixture
def measured_five(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["check_mech_standard_counts"])
    manifest = load_fleet_manifest()
    revisions = {}
    for name in DERIVED_FROM:
        root = tmp_path / name
        subprocess.run(["git", "init", "-q", root], check=True)
        monkeypatch.setenv(manifest.mechs[name.lower()].environment_variable, str(root))
        skills = root / ".claude/skills/example"
        skills.mkdir(parents=True)
        (skills / "SKILL.md").touch()
        jobs = root / ".github/workflows"
        jobs.mkdir(parents=True)
        (jobs / "test.yaml").write_text("jobs: {}  # persist-credentials: false\n")
        revisions[name] = _publish(root)
    return revisions


def test_count_reports_each_main_revision_and_ignores_uncommitted_files(measured_five, tmp_path, capsys):
    root = tmp_path / "CommunityMech"
    (root / ".claude/skills/example/extra.md").touch()
    (root / ".github/workflows/new.yml").write_text(
        "jobs:\n  build:\n    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - uses: actions/checkout@v4\n        with: {persist-credentials: false}\n"
        "      - uses: actions/checkout@v4\n        with: {persist-credentials: 'false'}\n"
    )
    main()
    report = capsys.readouterr().out
    assert "0 of 5 workflows" in report
    assert "1–1 skill files" in report
    for name, revision in measured_five.items():
        assert f"{name} {revision}" in report

    revision = _publish(root)
    main()
    report = capsys.readouterr().out
    assert f"CommunityMech {revision}" in report
    assert measured_five["CommunityMech"] not in report
    assert "1 of 6 workflows" in report
    assert "1–2 skill files" in report


@pytest.mark.parametrize("missing", [True, False], ids=["missing-folder", "unreadable-main"])
def test_count_requires_every_main_tree(measured_five, tmp_path, monkeypatch, capsys, missing):
    path = tmp_path / "unavailable"
    if not missing:
        subprocess.run(["git", "init", "-q", path], check=True)
    monkeypatch.setenv("TRAITMECH_ROOT", str(path))
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    assert ("TRAITMECH_ROOT" if missing else "origin/main") in output.err
