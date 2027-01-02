"""Tests for the fleet issue status report.

Same shape as the PR report's tests, for the same reason: the report is only
worth reading if "nothing open there" can be told from "we did not look", so
the failure and truncation paths get the coverage. Everything runs offline;
`collect()` reaches `gh` only through `_gh`, which is stubbed here.
"""
from __future__ import annotations

import csv as _csv
import json as _json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fleet_issue_status as fis  # noqa: E402
from fleet_issue_status import (  # noqa: E402
    TSV_COLUMNS,
    fleet_repository_identities,
    main,
    render,
    snapshot_is_complete,
    summarize,
    tsv_path,
    tsv_rows,
    write_tsv,
)

from kg_microbe_fleet import load_fleet_manifest  # noqa: E402

SNAP = "2026-09-13T10:00:00+00:00"
NOW = fis._parse_time(SNAP)


def _issue(number: int, **kw) -> dict:
    base = {
        "number": number, "title": f"Issue {number}", "labels": [],
        "assignees": [], "author": {"login": "someone"}, "milestone": None,
        "createdAt": "2026-09-01T00:00:00Z", "updatedAt": "2026-09-10T00:00:00Z",
        "url": f"https://example.invalid/issues/{number}",
    }
    base.update(kw)
    return base


def _pr(number: int, **kw) -> dict:
    base = {"number": number, "isDraft": False, "mergeable": "MERGEABLE"}
    base.update(kw)
    return base


def _data(**kw) -> dict:
    base = {
        "org": "CultureBotAI",
        "repos_queried": ["culturebotai-claw", "TraitMech"],
        "repository_identities": {
            "culturebotai-claw": "CultureBotAI/culturebotai-claw",
            "TraitMech": "CultureBotAI/TraitMech",
        },
        "issue_limit": 500,
        "pr_limit": 200,
        "include_prs": True,
        "issue_listing_truncated": [],
        "pr_listing_truncated": [],
        "issues": {"culturebotai-claw": [_issue(1)], "TraitMech": []},
        "prs": {"culturebotai-claw": [_pr(7)], "TraitMech": []},
        "errors": {},
    }
    base.update(kw)
    return base


# --------------------------------------------------------------------------
# fleet membership
# --------------------------------------------------------------------------

def test_the_sweep_queries_exactly_the_manifest_fleet():
    manifest = load_fleet_manifest()
    identities = fleet_repository_identities(manifest)
    for mech in manifest.mechs.values():
        assert mech.github in identities, f"{mech.key} is not swept"
    assert len(identities) == len(manifest.keys) + 1
    assert identities[0] == fis.CONTROL_PLANE_REPOSITORY


def test_an_org_repo_not_in_the_manifest_is_not_swept():
    assert "CultureBotAI/CultureBotAI.github.io" not in fleet_repository_identities()


def test_adding_a_mech_to_the_manifest_adds_it_to_the_sweep():
    """Membership is declared, not discovered."""
    manifest = load_fleet_manifest()
    before = fleet_repository_identities(manifest)

    class _Extended:
        mechs = {
            **manifest.mechs,
            "enzymemech": type("M", (), {"github": "CultureBotAI/EnzymeMech"})(),
        }
        keys = tuple(manifest.keys) + ("enzymemech",)

    after = fleet_repository_identities(_Extended())
    assert "CultureBotAI/EnzymeMech" not in before
    assert "CultureBotAI/EnzymeMech" in after


def test_repo_order_is_stable_and_follows_manifest_order():
    manifest = load_fleet_manifest()
    first = fleet_repository_identities(manifest)
    assert first == fleet_repository_identities(manifest)
    assert list(first[1:]) == [mech.github for mech in manifest.mechs.values()]


# --------------------------------------------------------------------------
# summaries are computed against the snapshot, not the wall clock
# --------------------------------------------------------------------------

def test_stale_and_oldest_are_measured_from_the_passed_now():
    issues = [
        _issue(1, createdAt="2026-01-01T00:00:00Z", updatedAt="2026-01-02T00:00:00Z"),
        _issue(2, createdAt="2026-09-10T00:00:00Z", updatedAt="2026-09-12T00:00:00Z"),
    ]
    late = fis._parse_time("2026-12-01T00:00:00+00:00")

    at_snapshot = summarize(issues, NOW, stale_days=60)
    much_later = summarize(issues, late, stale_days=60)

    assert at_snapshot["stale"] == 1
    assert much_later["stale"] == 2, "the same issues read later must age"
    assert at_snapshot["oldest_age_days"] == 255
    assert much_later["oldest_age_days"] == 334


def test_stale_boundary_is_inclusive_at_exactly_stale_days():
    exactly = _issue(1, updatedAt="2026-07-15T10:00:00Z")   # 60 days before SNAP
    one_less = _issue(2, updatedAt="2026-07-15T10:00:01Z")  # 59 days, 23:59:59
    assert summarize([exactly], NOW, 60)["stale"] == 1
    assert summarize([one_less], NOW, 60)["stale"] == 0


def test_a_timestamp_after_the_snapshot_is_clamped_to_zero_not_negative():
    """Clock skew between GitHub and the caller must not print `-1d` or put a
    negative age in the TSV."""
    future = _issue(1, createdAt="2026-09-14T00:00:00Z", updatedAt="2026-09-14T00:00:00Z")
    summary = summarize([future], NOW, 60)
    assert summary["oldest_age_days"] == 0
    assert summary["stale"] == 0
    row = tsv_rows(_data(issues={"culturebotai-claw": [future], "TraitMech": []}), SNAP)[0]
    assert row["age_days"] == 0 and row["days_since_update"] == 0


def test_unknown_mergeability_is_not_counted_as_a_conflict():
    """GitHub computes mergeability lazily; a freshly-pushed PR reports
    UNKNOWN. The column must count only what GitHub calls CONFLICTING, so the
    fixture carries every other value the field takes."""
    prs = [_pr(1, mergeable="UNKNOWN"), _pr(2, mergeable=None), _pr(3),
           _pr(4, mergeable="CONFLICTING")]
    assert fis._pr_summary(prs) == {"open": 4, "conflicts": 1, "drafts": 0}


def test_unassigned_counts_only_issues_with_no_assignee():
    issues = [_issue(1), _issue(2, assignees=[{"login": "a"}])]
    assert summarize(issues, NOW, 60)["unassigned"] == 1


def test_an_empty_repo_summarises_to_zeros_and_no_oldest():
    assert summarize([], NOW, 60) == {
        "open": 0, "unassigned": 0, "stale": 0, "oldest_age_days": None,
    }


# --------------------------------------------------------------------------
# the denominator
# --------------------------------------------------------------------------

def test_an_unqueryable_repo_is_named_and_the_totals_marked_lower_bounds():
    out = render(
        _data(issues={"culturebotai-claw": [_issue(1)]},
              prs={"culturebotai-claw": []},
              errors={"TraitMech": "issues: HTTP 502"}),
        SNAP, 60,
    )
    assert "ERROR TraitMech: NOT QUERIED — issues: HTTP 502" in out
    assert "lower bounds" in out
    assert "TraitMech=0" not in out
    # and the table row says so rather than showing a plausible zero
    row = next(ln for ln in out.splitlines() if ln.startswith("TraitMech"))
    assert "NOT QUERIED" in row
    assert " 0 " not in row


def test_every_queried_repo_appears_in_coverage_including_empty_ones():
    out = render(_data(), SNAP, 60)
    assert "TraitMech=0" in out
    assert "culturebotai-claw=1" in out
    assert "queried 2 repos" in out


def test_issue_truncation_names_the_affected_repos_and_the_flag():
    out = render(_data(issue_listing_truncated=["CultureMech"], issue_limit=30), SNAP, 60)
    assert "--issue-limit (30)" in out
    assert "CultureMech" in out


def test_pr_truncation_is_reported_separately():
    out = render(_data(pr_listing_truncated=["TraitMech"], pr_limit=5), SNAP, 60)
    assert "--pr-limit (5)" in out


def test_clean_run_makes_no_warning_noise():
    out = render(_data(), SNAP, 60)
    assert "WARNING" not in out
    assert "ERROR" not in out
    assert "lower bound" not in out


def test_headline_totals_match_the_rows():
    data = _data(issues={"culturebotai-claw": [_issue(1), _issue(2)], "TraitMech": [_issue(3)]},
                 prs={"culturebotai-claw": [_pr(9), _pr(8, mergeable="CONFLICTING")],
                      "TraitMech": [_pr(4, isDraft=True)]})
    out = render(data, SNAP, 60)
    assert "fleet: 3; open PRs: 3" in out
    claw = next(ln for ln in out.splitlines() if ln.startswith("culturebotai-claw"))
    assert claw.split()[-8:-5] == ["2", "1", "0"]   # PRs, CONFLICTS, DRAFTS
    trait = next(ln for ln in out.splitlines() if ln.startswith("TraitMech"))
    assert trait.split()[-8:-5] == ["1", "0", "1"]


def test_no_prs_mode_drops_the_pr_columns_and_headline():
    out = render(_data(include_prs=False), SNAP, 60)
    assert "open PRs" not in out
    assert "CONFLICTS" not in out


def test_the_report_says_that_issue_counts_exclude_pull_requests():
    """GitHub's open_issues_count includes PRs; the report's number does not,
    and a reader comparing it to the repository badge needs to know why."""
    assert "exclude pull requests" in render(_data(), SNAP, 60)


# --------------------------------------------------------------------------
# collect() -- detection, not just rendering
# --------------------------------------------------------------------------

def _fake_gh(issues_by_repo: dict[str, int], prs_by_repo: dict[str, int] | None = None,
             fail: dict[str, str] | None = None):
    """Stand in for `gh issue list` / `gh pr list`, honouring --limit and
    returning newest-first as the real one does."""
    prs_by_repo = prs_by_repo or {}
    fail = fail or {}

    def _gh(args, timeout=60):
        kind = args[0]
        repo = args[args.index("--repo") + 1].split("/")[1]
        limit = int(args[args.index("--limit") + 1])
        if fail.get(f"{kind}:{repo}"):
            raise fis.GhError(fail[f"{kind}:{repo}"])
        total = (issues_by_repo if kind == "issue" else prs_by_repo).get(repo, 0)
        numbers = sorted(range(1, total + 1), reverse=True)[:limit]
        if kind == "issue":
            return _json.dumps([_issue(i) for i in numbers])
        return _json.dumps([_pr(i) for i in numbers])
    return _gh


def test_collect_records_issue_truncation_per_repo(monkeypatch):
    monkeypatch.setattr(fis, "_gh", _fake_gh({"TraitMech": 4, "CultureMech": 1}))
    data = fis.collect(issue_limit=3, pr_limit=50)
    assert data["issue_listing_truncated"] == ["TraitMech"]
    assert len(data["issues"]["TraitMech"]) == 3
    assert not snapshot_is_complete(data)


def test_exactly_the_limit_is_not_truncation(monkeypatch):
    monkeypatch.setattr(fis, "_gh", _fake_gh({"TraitMech": 3}))
    data = fis.collect(issue_limit=3, pr_limit=50)
    assert data["issue_listing_truncated"] == []
    assert snapshot_is_complete(data)


def test_the_probe_row_is_never_counted(monkeypatch):
    monkeypatch.setattr(fis, "_gh", _fake_gh({"TraitMech": 10}))
    data = fis.collect(issue_limit=3, pr_limit=50)
    assert [i["number"] for i in data["issues"]["TraitMech"]] == [10, 9, 8]


def test_pr_truncation_is_detected_independently(monkeypatch):
    monkeypatch.setattr(fis, "_gh", _fake_gh({"TraitMech": 1}, {"TraitMech": 3}))
    data = fis.collect(issue_limit=50, pr_limit=2)
    assert data["pr_listing_truncated"] == ["TraitMech"]
    assert data["issue_listing_truncated"] == []


def test_a_failing_issue_query_is_captured_and_the_repo_left_out_of_totals(monkeypatch):
    monkeypatch.setattr(
        fis, "_gh", _fake_gh({"TraitMech": 2}, fail={"issue:CultureMech": "HTTP 502"})
    )
    data = fis.collect(issue_limit=50, pr_limit=50)
    assert data["errors"]["CultureMech"] == "issues: HTTP 502"
    assert "CultureMech" not in data["issues"]
    assert "CultureMech" not in data["prs"]
    assert len(data["issues"]["TraitMech"]) == 2


def test_a_failing_pr_query_marks_the_whole_row_not_half_of_it(monkeypatch):
    """Issues fetched and PRs not: showing the issue count beside a blank PR
    column would read as "no PRs". The row is an error."""
    monkeypatch.setattr(
        fis, "_gh", _fake_gh({"TraitMech": 2}, fail={"pr:TraitMech": "timeout"})
    )
    data = fis.collect(issue_limit=50, pr_limit=50)
    assert data["errors"]["TraitMech"].startswith("prs: ")
    assert "TraitMech" not in data["issues"]


def test_the_cap_keeps_the_newest_even_if_gh_returns_them_unordered(monkeypatch):
    """Sorting happens before the slice. `gh` returns newest-first today, which
    is exactly why the fixture must not: with a sorted fake, slicing before
    sorting gives the same answer and the property is untested."""
    def _unordered_gh(args, timeout=60):
        limit = int(args[args.index("--limit") + 1])
        return _json.dumps([_issue(i) for i in [3, 9, 1, 7, 5][:limit]])
    monkeypatch.setattr(fis, "_gh", _unordered_gh)
    issues, truncated = fis.open_issues("CultureBotAI/TraitMech", 3)
    assert [i["number"] for i in issues] == [9, 7, 3]
    assert truncated is True


def test_no_prs_mode_never_calls_gh_pr(monkeypatch):
    calls = []

    def _gh(args, timeout=60):
        calls.append(args[0])
        if args[0] == "pr":
            raise AssertionError("pr list must not be queried with --no-prs")
        return _json.dumps([])
    monkeypatch.setattr(fis, "_gh", _gh)
    data = fis.collect(issue_limit=5, pr_limit=5, include_prs=False)
    assert set(calls) == {"issue"}
    assert data["include_prs"] is False
    # and --json must not carry a plausible zero for a query never made
    assert data["prs"] == {}
    assert "culturebotai-claw" in data["issues"]


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def test_nonpositive_limits_are_rejected_before_any_gh_call(capsys, monkeypatch):
    def _never(args, timeout=60):
        raise AssertionError("gh must not be called for a rejected argument")
    monkeypatch.setattr(fis, "_gh", _never)
    monkeypatch.setattr(fis.shutil, "which", _never)
    assert main(["--issue-limit", "0", "--no-tsv"]) == 2
    assert main(["--pr-limit", "-1", "--no-tsv"]) == 2
    assert main(["--stale-days", "-1", "--no-tsv"]) == 2
    assert main(["--closed-days", "0", "--no-tsv"]) == 2

    # A valid limit reaches executable lookup, still without running gh.
    looked_up = []
    monkeypatch.setattr(fis.shutil, "which", looked_up.append)
    assert main(["--issue-limit", "1", "--no-tsv"]) == 2
    assert looked_up == ["gh"]
    assert "gh not found on PATH" in capsys.readouterr().err


def test_main_returns_nonzero_for_an_incomplete_snapshot(monkeypatch, capsys):
    monkeypatch.setattr(fis.shutil, "which", lambda command: "/usr/bin/gh")
    monkeypatch.setattr(
        fis, "collect",
        lambda issue_limit, pr_limit, include_prs: _data(issue_listing_truncated=["TraitMech"]),
    )
    assert main(["--no-tsv"]) == 1
    assert "WARNING" in capsys.readouterr().out


def test_main_returns_zero_for_a_complete_snapshot(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(fis.shutil, "which", lambda command: "/usr/bin/gh")
    monkeypatch.setattr(fis, "collect", lambda issue_limit, pr_limit, include_prs: _data())
    assert main(["--tsv-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Snapshot:" in out
    assert list(tmp_path.glob("fleet_issue_status_*.tsv"))


# --------------------------------------------------------------------------
# the TSV
# --------------------------------------------------------------------------

def _read(path):
    with open(path) as f:
        return list(_csv.DictReader(f, delimiter="\t"))


def test_tsv_is_datestamped_from_the_snapshot_not_the_clock(tmp_path):
    assert write_tsv(_data(), tmp_path, SNAP).name == "fleet_issue_status_2026-09-13.tsv"


def test_an_incomplete_snapshot_is_marked_partial_in_the_filename(tmp_path):
    for bad in ({"errors": {"TraitMech": "issues: 502"}},
                {"issue_listing_truncated": ["CultureMech"]},
                {"pr_listing_truncated": ["CultureMech"]}):
        assert write_tsv(_data(**bad), tmp_path, SNAP).name.endswith(".partial.tsv"), bad


def test_rerun_removes_the_stale_opposite_completeness_marker(tmp_path):
    complete = write_tsv(_data(), tmp_path, SNAP)
    partial = write_tsv(_data(errors={"TraitMech": "issues: 502"}), tmp_path, SNAP)
    assert partial.exists() and not complete.exists()
    complete = write_tsv(_data(), tmp_path, SNAP)
    assert complete.exists() and not partial.exists()


def test_tsv_header_matches_the_declared_columns_exactly(tmp_path):
    p = write_tsv(_data(), tmp_path, SNAP)
    with open(p) as f:
        assert f.readline().rstrip("\n").split("\t") == list(TSV_COLUMNS)


def test_tsv_rows_carry_labels_assignees_and_ages(tmp_path):
    data = _data(issues={"culturebotai-claw": [_issue(
        1, labels=[{"name": "bug"}, {"name": "needs-human"}],
        assignees=[{"login": "a"}, {"login": "b"}],
        milestone={"title": "v2"},
        createdAt="2026-09-03T10:00:00Z", updatedAt="2026-09-11T10:00:00Z",
    )], "TraitMech": []})
    row = _read(write_tsv(data, tmp_path, SNAP))[0]
    assert row["labels"] == "bug,needs-human"
    assert row["assignees"] == "a,b"
    assert row["milestone"] == "v2"
    assert row["age_days"] == "10"
    assert row["days_since_update"] == "2"


def test_a_tab_or_newline_in_any_field_cannot_shift_the_columns(tmp_path):
    data = _data(issues={"culturebotai-claw": [_issue(
        1, title="a\tb\nc", labels=[{"name": "x\ty"}])], "TraitMech": []})
    raw = write_tsv(data, tmp_path, SNAP).read_text().splitlines()[1]
    cells = raw.split("\t")
    assert len(cells) == len(TSV_COLUMNS)
    assert cells[4] == "a b c"
    assert cells[5] == "x y"


@pytest.mark.parametrize("title", ["=SUM(A1)", "+1", "-2", "@x"])
def test_formula_titles_are_neutralized(tmp_path, title):
    data = _data(issues={"culturebotai-claw": [_issue(1, title=title)], "TraitMech": []})
    assert _read(write_tsv(data, tmp_path, SNAP))[0]["title"] == "'" + title


def test_the_file_contains_no_quoting_at_all(tmp_path):
    data = _data(issues={"culturebotai-claw": [_issue(1, title='has "quotes"')], "TraitMech": []})
    body = write_tsv(data, tmp_path, SNAP).read_text().splitlines()[1]
    assert not body.startswith('"') and '""' not in body


def test_tsv_rows_follow_the_fixed_repo_order():
    data = _data(issues={"culturebotai-claw": [_issue(5)], "TraitMech": [_issue(9)]})
    assert [r["repo"] for r in tsv_rows(data, SNAP)] == ["culturebotai-claw", "TraitMech"]


def test_tsv_path_is_pure(tmp_path):
    p = tsv_path(tmp_path, SNAP, complete=True)
    assert not p.exists() and p.parent == tmp_path


def test_snapshot_transition_is_serialized_under_one_persistent_lock(
    tmp_path, monkeypatch
):
    """#416, #417: `fleet_issue_status.write_tsv` uses the same persistent
    per-date snapshot lock and counterpart cleanup as `fleet_pr_status`."""
    complete = tsv_path(tmp_path, SNAP, complete=True)
    partial = tsv_path(tmp_path, SNAP, complete=False)
    partial.write_text("stale partial snapshot", encoding="utf-8")
    lock_path = fis._snapshot_lock_path(tmp_path, SNAP)
    events = []
    lock_held = False
    real_flock = fis.fcntl.flock
    real_replace = fis.os.replace
    real_unlink = fis.Path.unlink

    def tracking_flock(fd, operation):
        nonlocal lock_held
        if operation == fis.fcntl.LOCK_EX:
            assert not lock_held
            lock_held = True
            events.append("lock")
        elif operation == fis.fcntl.LOCK_UN:
            assert lock_held
            events.append("unlock")
            lock_held = False
        return real_flock(fd, operation)

    def tracking_replace(source, destination):
        assert lock_held
        events.append("replace")
        return real_replace(source, destination)

    def tracking_unlink(path, *args, **kwargs):
        assert path != lock_path, "the stable lock file must never be unlinked"
        if path in {complete, partial}:
            assert lock_held
            events.append("delete-counterpart")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(fis.fcntl, "flock", tracking_flock)
    monkeypatch.setattr(fis.os, "replace", tracking_replace)
    monkeypatch.setattr(fis.Path, "unlink", tracking_unlink)

    assert write_tsv(_data(), tmp_path, SNAP) == complete
    assert events == ["lock", "replace", "delete-counterpart", "unlock"]
    assert lock_path.exists()
    assert lock_path.stat().st_mode & 0o777 == 0o600


def test_backlog_order_is_descending_with_stable_ties_and_errors_last():
    data = _data(
        repos_queried=["unknown", "small", "tie-first", "largest", "tie-last"],
        repository_identities={name: f"Org/{name}" for name in
                               ("unknown", "small", "tie-first", "largest", "tie-last")},
        issues={"small": [], "tie-first": [_issue(1)],
                "largest": [_issue(2), _issue(1)], "tie-last": [_issue(1)]},
        errors={"unknown": "issues: unavailable"}, include_prs=False,
    )
    expected = ["largest", "tie-first", "tie-last", "small", "unknown"]
    assert fis.ranked_repositories(data) == expected
    assert [row["repo"] for row in fis.repository_summary(data, SNAP, 60)] == expected
    assert [row["repo"] for row in tsv_rows(data, SNAP)] == ["largest", "largest", "tie-first", "tie-last"]
    text = render(data, SNAP, 60)
    assert [line.split()[0] for line in text.splitlines() if line.split() and
            line.split()[0] in expected] == expected
    assert fis.repository_summary(data, SNAP, 60)[-1]["open"] is None


def _annotation(**overrides):
    return {"updated_at": "2026-09-10T00:00:00Z", "review_priority": "P1",
            "review_action": "keep", "review_reason": "Failure reproduced",
            "review_evidence": "src/parser.py at abc123; failing acceptance test", **overrides}


def test_review_overlay_is_consistent_in_json_rows_tsv_markdown_and_summary(tmp_path):
    data = _data(issues={"culturebotai-claw": [_issue(3), _issue(2), _issue(1)], "TraitMech": [_issue(1)]})
    path = tmp_path / "triage.json"
    path.write_text(_json.dumps({
        "CultureBotAI/culturebotai-claw#1": _annotation(),
        "CultureBotAI/culturebotai-claw#2": _annotation(review_priority="Unranked", review_action="close"),
        "CultureBotAI/culturebotai-claw#3": _annotation(review_priority="P3", review_action="defer", defer_until="Dependency releases"),
    }))
    data["triage"] = fis.load_triage(path, data)
    rows = fis.issue_rows(data, SNAP)
    assert [row["review_action"] for row in rows] == ["defer", "close", "keep", "unreviewed"]
    assert rows[-1]["review_priority"] == "Unranked"
    assert fis.repository_summary(data, SNAP, 60)[0] == {
        "repo": "culturebotai-claw", "repository": "CultureBotAI/culturebotai-claw",
        "open": 3, "unassigned": 3, "stale": 0, "oldest_age_days": 12,
        "reviewed": 3, "unreviewed": 0, "keep": 1, "close": 1, "defer": 1,
        "status": "complete", "prs": {"open": 1, "conflicts": 0, "drafts": 0},
    }
    saved = _read(write_tsv(data, tmp_path, SNAP))
    assert saved[0]["defer_until"] == "Dependency releases"
    assert saved[-1]["issue_key"] == "CultureBotAI/TraitMech#1"
    markdown = fis.render_markdown(data, SNAP, 60)
    row = _markdown_summary_row(markdown, "culturebotai-claw")
    assert {key: row[key] for key in ("Open issues", "Reviewed", "Unreviewed", "Keep", "Close", "Defer", "Coverage")} == {
        "Open issues": "3", "Reviewed": "3", "Unreviewed": "0", "Keep": "1",
        "Close": "1", "Defer": "1", "Coverage": "complete",
    }
    assert "| P3 | defer |" in markdown


@pytest.mark.parametrize("changes,match", [
    ({"updated_at": "2026-09-09T00:00:00Z"}, "stale triage"),
    ({"review_priority": "urgent"}, "review_priority"),
    ({"review_priority": []}, "review_priority"),
    ({"review_action": "done"}, "review_action"),
    ({"review_action": "defer"}, "revisit date or trigger"),
    ({"review_action": "close"}, "no remaining priority"),
    ({"review_evidence": ""}, "review_evidence required"),
    ({"defer_until": "tomorrow"}, "only applies to defer"),
    ({"unknown": "value"}, "invalid triage fields"),
])
def test_invalid_or_stale_annotations_are_refused(tmp_path, changes, match):
    path = tmp_path / "triage.json"
    path.write_text(_json.dumps({"CultureBotAI/culturebotai-claw#1": _annotation(**changes)}))
    with pytest.raises(ValueError, match=match):
        fis.load_triage(path, _data())


def test_unknown_and_duplicate_annotations_are_refused(tmp_path):
    path = tmp_path / "triage.json"
    path.write_text(_json.dumps({"Other/repo#1": _annotation()}))
    with pytest.raises(ValueError, match="not in fetched open set"):
        fis.load_triage(path, _data())
    path.write_text('{"CultureBotAI/culturebotai-claw#1": {}, "CultureBotAI/culturebotai-claw#1": {}}')
    with pytest.raises(ValueError, match="duplicate triage key"):
        fis.load_triage(path, _data())


def test_markdown_escapes_untrusted_cells_and_preserves_coverage():
    data = _data(issues={"culturebotai-claw": [_issue(1, title="a|b\n<script>[click](x)`*_")], "TraitMech": []})
    out = fis.render_markdown(data, SNAP, 60)
    row = next(line for line in out.splitlines() if line.startswith("| [CultureBotAI/"))
    assert row.count("|") == 9
    assert "a&#124;b &lt;script&gt;&#91;click&#93;(x)&#96;&#42;&#95;" in row
    assert "https://github.com/CultureBotAI/culturebotai-claw/issues/1" in row
    assert "issue counts exclude pull requests" in out
    partial = fis.render_markdown(_data(errors={"TraitMech": "HTTP 502"}), SNAP, 60)
    summary = _markdown_summary_row(partial, "TraitMech")
    assert summary["Coverage"] == "error"
    assert all(value == "?" for key, value in summary.items() if key not in {"Repository", "Coverage"})
    assert "NOT QUERIED" in partial and "lower bounds" in partial


def _markdown_summary_row(markdown, repo):
    lines = markdown.splitlines()
    header = next(line for line in lines if line.startswith("| Repository |"))
    row = next(line for line in lines if line.startswith(f"| {repo} |"))
    headings = [value.strip() for value in header.strip("|").split("|")]
    values = [value.strip() for value in row.strip("|").split("|")]
    assert len(headings) == len(values)
    return dict(zip(headings, values))


def test_markdown_preserves_backlog_and_optional_pr_metrics():
    """#1198: review columns must add to the existing inventory metrics."""
    data = _data(
        issues={"culturebotai-claw": [
            _issue(1, createdAt="2026-01-01T00:00:00Z", updatedAt="2026-01-02T00:00:00Z"),
            _issue(2, assignees=[{"login": "assigned"}]), _issue(3),
        ], "TraitMech": []},
        prs={"culturebotai-claw": [
            _pr(1, isDraft=True, mergeable="CONFLICTING"),
            _pr(2, isDraft=True, mergeable="CONFLICTING"),
            _pr(3, isDraft=True), _pr(4),
        ], "TraitMech": []},
    )
    markdown = fis.render_markdown(data, SNAP, 60)
    row = _markdown_summary_row(markdown, "culturebotai-claw")
    assert {key: row[key] for key in ("Open issues", "Unassigned", "Stale 60d+", "Oldest (days)",
                                     "PRs", "Conflicts", "Drafts")} == {
        "Open issues": "3", "Unassigned": "2", "Stale 60d+": "1", "Oldest (days)": "255",
        "PRs": "4", "Conflicts": "2", "Drafts": "3",
    }
    assert row["Unreviewed"] == "3"
    assert _markdown_summary_row(markdown, "TraitMech")["Oldest (days)"] == ""
    no_prs = fis.render_markdown({**data, "include_prs": False}, SNAP, 60)
    no_pr_row = _markdown_summary_row(no_prs, "culturebotai-claw")
    assert not {"PRs", "Conflicts", "Drafts"} & no_pr_row.keys()
    assert no_pr_row["Stale 60d+"] == "1"


def _rest_issue(number):
    issue = _issue(number)
    return {"number": number, "title": issue["title"], "user": issue["author"],
            "created_at": issue["createdAt"], "updated_at": issue["updatedAt"],
            "html_url": issue["url"], "labels": [], "assignees": [], "milestone": None}


def _paginated_gh(pages, total=2, identity="CultureBotAI/TraitMech", errors=None):
    def fake(args, timeout=60):
        if args[1] == "graphql":
            return _json.dumps({"data": {"repository": {"nameWithOwner": identity,
                                                       "issues": {"totalCount": total}}}, "errors": errors})
        assert "--paginate" in args and "--slurp" in args
        return _json.dumps(pages)
    return fake


def test_all_issues_reads_every_page_excludes_prs_and_checks_independent_count(monkeypatch):
    pages = [[_rest_issue(1), {**_rest_issue(3), "pull_request": {}}], [_rest_issue(2)]]
    monkeypatch.setattr(fis, "_gh", _paginated_gh(pages))
    data = fis.collect(1, 1, False, all_issues=True, selected_repositories=["CultureBotAI/TraitMech"])
    assert data["repos_queried"] == ["TraitMech"]
    assert [issue["number"] for issue in data["issues"]["TraitMech"]] == [2, 1]
    assert snapshot_is_complete(data)
    assert data["all_issues"] is True


@pytest.mark.parametrize("pages,total,identity,errors", [
    ([[_rest_issue(1)]], 2, "CultureBotAI/TraitMech", None),
    ([[_rest_issue(1)], [_rest_issue(1)]], 2, "CultureBotAI/TraitMech", None),
    ([[_rest_issue(1)]], 1, "Other/TraitMech", None),
    ([[_rest_issue(1)]], 1, "CultureBotAI/TraitMech", [{"message": "access denied"}]),
])
def test_all_issue_acquisition_failures_remain_visible(monkeypatch, pages, total, identity, errors):
    monkeypatch.setattr(fis, "_gh", _paginated_gh(pages, total, identity, errors))
    data = fis.collect(1, 1, False, all_issues=True, selected_repositories=["CultureBotAI/TraitMech"])
    assert data["errors"]["TraitMech"].startswith("issues:")
    assert data["issues"] == {}
    assert not snapshot_is_complete(data)


def test_unknown_repository_is_refused_before_network(monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError("network must not be used")
    monkeypatch.setattr(fis, "_gh", never)
    with pytest.raises(ValueError, match="outside manifest"):
        fis.collect(10, 10, selected_repositories=["Other/Unrelated"])


def test_json_exposes_ordered_summary_and_raw_review_rows(monkeypatch, capsys):
    monkeypatch.setattr(fis.shutil, "which", lambda command: "/usr/bin/gh")
    monkeypatch.setattr(fis, "collect", lambda *args, **kwargs: _data())
    assert main(["--json", "--no-tsv"]) == 0
    payload = _json.loads(capsys.readouterr().out)
    assert payload["repository_summary"][0]["repo"] == "culturebotai-claw"
    assert payload["issue_rows"][0]["review_action"] == "unreviewed"


def test_markdown_file_and_json_share_one_acquisition(monkeypatch, capsys, tmp_path):
    calls = []
    def collect(*args, **kwargs):
        calls.append((args, kwargs))
        return _data()
    monkeypatch.setattr(fis.shutil, "which", lambda command: "/usr/bin/gh")
    monkeypatch.setattr(fis, "collect", collect)
    path = tmp_path / "report.md"
    assert main(["--json", "--markdown-file", str(path), "--tsv-dir", str(tmp_path)]) == 0
    output = capsys.readouterr()
    data = _json.loads(output.out)
    assert len(calls) == 1
    assert path.read_text() == fis.render_markdown(_data(), data["snapshot_utc"], 60) + "\n"
    assert "Snapshot:" in output.err
    assert list(tmp_path.glob("*.tsv"))


def _closed_issue(number, closed_at, **overrides):
    return {"number": number, "html_url": f"https://github.com/Org/repo/issues/{number}",
            "state": "closed", "closed_at": closed_at, **overrides}


def test_closed_window_includes_both_boundaries_excludes_prs_and_reopened(monkeypatch):
    pages = [[
        _closed_issue(1, "2026-09-06T10:00:00Z"),
        _closed_issue(2, "2026-09-13T10:00:00Z"),
        _closed_issue(3, "2026-09-10T12:00:00Z"),
        _closed_issue(4, "2026-09-06T09:59:59Z"),
    ], [
        _closed_issue(5, "2026-09-13T10:00:01Z"),
        _closed_issue(6, "2026-09-10T12:00:00Z", pull_request={}),
        _closed_issue(7, None, state="open"),
    ]]
    calls = []
    def fake(args, timeout=60):
        calls.append(args)
        return _json.dumps(pages)
    monkeypatch.setattr(fis, "_gh", fake)
    data = _data()
    fis.enrich_closed_issues(data, 7, SNAP)
    assert data["closed_window"] == {
        "days": 7, "start_utc": "2026-09-06T10:00:00Z", "end_utc": "2026-09-13T10:00:00Z",
        "inclusive": True, "semantics": "currently_closed_latest_closure",
    }
    assert len(calls) == 2
    for args in calls:
        assert "--paginate" in args and "--slurp" in args
        assert "state=closed" in args[-1] and "since=2026-09-06T09:59:59Z" in args[-1]
    for repo in data["repos_queried"]:
        assert [item["number"] for item in data["closed_issues"][repo]] == [3, 2, 1]
    assert data["closed_errors"] == {}
    assert snapshot_is_complete(data)
    summary = fis.repository_summary(data, SNAP, 60)
    assert all(row["closed_in_window"] == 3 and row["closed_status"] == "complete" for row in summary)
    markdown = fis.render_markdown(data, SNAP, 60)
    assert _markdown_summary_row(markdown, "TraitMech")["Closed in last 7 days"] == "3"
    assert "latest closure" in markdown and "currently closed" in markdown
    text = render(data, SNAP, 60)
    assert "CLOSED 7d" in text


def test_closed_failure_preserves_open_ranking_and_marks_unknown(monkeypatch):
    def fake(args, timeout=60):
        if "TraitMech" in args[-1]:
            raise fis.GhError("HTTP 503")
        return "[[]]"
    monkeypatch.setattr(fis, "_gh", fake)
    data = _data(issues={"culturebotai-claw": [_issue(1)], "TraitMech": [_issue(2), _issue(1)]})
    fis.enrich_closed_issues(data, 7, SNAP)
    summary = fis.repository_summary(data, SNAP, 60)
    assert summary[0]["repo"] == "TraitMech" and summary[0]["open"] == 2
    assert summary[0]["closed_in_window"] is None
    assert summary[0]["closed_status"] == "error" and summary[0]["status"] == "partial"
    assert summary[1]["closed_in_window"] == 0
    assert data["errors"] == {} and data["closed_errors"] == {"TraitMech": "HTTP 503"}
    assert "TraitMech" not in data["closed_issues"]
    assert not snapshot_is_complete(data)
    markdown = fis.render_markdown(data, SNAP, 60)
    row = _markdown_summary_row(markdown, "TraitMech")
    assert row["Open issues"] == "2" and row["Closed in last 7 days"] == "?"
    assert "closed count unavailable" in markdown and "HTTP 503" in markdown


@pytest.mark.parametrize("pages", [
    [[_closed_issue(1, "2026-09-10T12:00:00Z")], [_closed_issue(1, "2026-09-10T12:00:00Z")]],
    [[_closed_issue(1, None)]],
    [[_closed_issue(1, "2026-09-10T12:00:00")]],
])
def test_malformed_or_duplicate_closed_results_are_unknown(monkeypatch, pages):
    monkeypatch.setattr(fis, "_gh", lambda *args, **kwargs: _json.dumps(pages))
    data = _data()
    fis.enrich_closed_issues(data, 7, SNAP)
    assert set(data["closed_errors"]) == set(data["repos_queried"])
    assert data["closed_issues"] == {}
    assert not snapshot_is_complete(data)


def test_closed_failures_exit_nonzero_but_retain_json_open_counts(monkeypatch, capsys):
    monkeypatch.setattr(fis.shutil, "which", lambda command: "/usr/bin/gh")
    monkeypatch.setattr(fis, "collect", lambda *args, **kwargs: _data())
    def unavailable(*args, **kwargs):
        raise fis.GhError("offline")
    monkeypatch.setattr(fis, "_gh", unavailable)
    assert main(["--closed-days", "7", "--json", "--no-tsv"]) == 1
    payload = _json.loads(capsys.readouterr().out)
    assert payload["repository_summary"][0]["open"] == 1
    assert payload["repository_summary"][0]["closed_in_window"] is None
    assert payload["closed_window"]["end_utc"] == payload["snapshot_utc"].replace("+00:00", "Z")


def test_nonpositive_closed_days_rejected_before_network(monkeypatch, capsys):
    def never(*args, **kwargs):
        raise AssertionError("must reject before network")
    monkeypatch.setattr(fis, "collect", never)
    assert main(["--closed-days", "0", "--no-tsv"]) == 2
    assert main(["--closed-days", "-1", "--no-tsv"]) == 2



