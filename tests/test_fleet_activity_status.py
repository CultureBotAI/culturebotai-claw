"""Tests for the fleet activity report.

Every case here is a way the table could be plausible and wrong: an event
counted from outside the window, a merge-queue ref counted as someone's branch,
a repository that failed reading as a quiet one, or a duration stretched by a
workflow that was triggered again days later.

Everything runs offline; `_gh` is the only thing that reaches GitHub.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fleet_activity_status as fas  # noqa: E402
from _fleet_common import GhError  # noqa: E402

END = dt.datetime(2026, 12, 4, 0, 0, tzinfo=dt.timezone.utc)
START = END - dt.timedelta(days=7)
REPO = "Org/Alpha"


def _pr(number: int, created: str, merged: str | None = None, closed: str | None = None, **kw) -> dict:
    return {
        "number": number, "title": f"PR {number}", "url": f"u/{number}",
        "state": "MERGED" if merged else "CLOSED" if closed else "OPEN",
        "createdAt": created, "mergedAt": merged, "closedAt": closed or merged,
        "updatedAt": closed or merged or created,
        "timelineItems": {"nodes": []}, "commits": {"nodes": []}, **kw,
    }


def _issue(created: str, closed: str | None = None, state: str = "OPEN") -> dict:
    return {"number": 1, "title": "", "url": "", "state": state, "createdAt": created,
            "closedAt": closed, "updatedAt": closed or created}


def _checks(*runs: tuple[int, str, str | None], state: str = "SUCCESS") -> dict:
    return {"nodes": [{"commit": {"statusCheckRollup": {"state": state, "contexts": {"nodes": [
        {"__typename": "CheckRun", "startedAt": started, "completedAt": completed,
         "conclusion": "SUCCESS", "checkSuite": {"databaseId": suite}}
        for suite, started, completed in runs
    ]}}}}]}


def _fake_gh(prs=(), issues=(), created=(), deleted=(), name=REPO, page_size=100):
    """Answer the script's GitHub calls from lists already in newest-first order."""
    calls: list[str] = []

    def gh(args, timeout=60):
        joined = " ".join(args)
        calls.append(joined)
        if "/activity?" in joined:
            return json.dumps([list(created if "branch_creation" in joined else deleted)])
        items = list(prs if "items:pullRequests" in joined else issues)
        cursor = next((int(a.split("=")[1]) for a in args if a.startswith("cursor=")), 0)
        page = items[cursor:cursor + page_size]
        return json.dumps({"data": {"repository": {
            "nameWithOwner": name, "open": {"totalCount": 3},
            "items": {"nodes": page, "pageInfo": {
                "hasNextPage": cursor + page_size < len(items), "endCursor": str(cursor + page_size)}},
        }}})

    gh.calls = calls
    return gh


def _row(monkeypatch, **kw) -> dict:
    monkeypatch.setattr(fas, "_gh", _fake_gh(**kw))
    return fas.summarize([fas.repository_activity(REPO, START, END)])


def test_each_event_is_counted_by_its_own_time(monkeypatch):
    row = _row(monkeypatch, prs=[
        _pr(4, "2026-12-01T00:00:00Z", merged="2026-12-02T00:00:00Z"),       # opened and merged
        _pr(3, "2026-11-01T00:00:00Z", merged="2026-12-01T00:00:00Z"),       # merged only
        _pr(2, "2026-11-30T00:00:00Z", closed="2026-12-01T00:00:00Z"),       # opened, closed unmerged
        _pr(1, "2026-11-01T00:00:00Z", merged="2026-11-02T00:00:00Z",
            updatedAt="2026-12-01T00:00:00Z"),                                # only commented on
    ])
    assert (row["prs_opened"], row["prs_merged"], row["prs_closed_unmerged"]) == (2, 2, 1)
    assert row["prs_open_now"] == 3


def test_events_after_the_window_end_are_not_counted(monkeypatch):
    row = _row(monkeypatch, prs=[_pr(1, "2026-12-04T00:00:01Z")],
               issues=[_issue("2026-12-04T00:00:01Z")])
    assert row["prs_opened"] == row["issues_opened"] == 0


def test_a_reopened_issue_or_pr_does_not_count_as_closed(monkeypatch):
    closed = "2026-12-01T00:00:00Z"
    row = _row(monkeypatch, prs=[_pr(1, "2026-11-01T00:00:00Z", closed=closed, state="OPEN")],
               issues=[_issue("2026-11-01T00:00:00Z", closed, "OPEN")])
    assert row["prs_closed_unmerged"] == row["issues_closed"] == 0
    row = _row(monkeypatch, issues=[_issue("2026-11-01T00:00:00Z", closed, "CLOSED")])
    assert row["issues_closed"] == 1


def test_merge_queue_refs_are_not_branches(monkeypatch):
    row = _row(
        monkeypatch,
        created=[{"timestamp": "2026-12-01T00:00:00Z", "ref": "refs/heads/gh-readonly-queue/main/pr-1-abc"},
                 {"timestamp": "2026-12-01T00:00:00Z", "ref": "refs/heads/feat/x"},
                 {"timestamp": "2026-11-01T00:00:00Z", "ref": "refs/heads/feat/old"}],
        deleted=[{"timestamp": "2026-12-01T00:00:00Z", "ref": "refs/heads/gh-readonly-queue/main/pr-1-abc"}],
    )
    assert (row["branches_created"], row["branches_deleted"]) == (1, 0)


def test_ci_time_is_the_longest_workflow_not_the_span_between_triggers():
    pr = _pr(1, "2026-12-01T00:00:00Z", commits=_checks(
        (1, "2026-12-01T00:00:00Z", "2026-12-01T00:02:00Z"),
        (1, "2026-12-01T00:02:00Z", "2026-12-01T00:10:00Z"),
        (2, "2026-12-03T00:00:00Z", "2026-12-03T00:01:00Z"),  # re-triggered two days later
    ))
    assert fas.ci_seconds(pr) == 600


def test_a_rerun_of_failed_jobs_does_not_count_the_gap():
    pr = _pr(1, "2026-12-01T00:00:00Z", commits=_checks(
        (1, "2026-11-30T10:00:00Z", "2026-11-30T10:05:00Z"),
        (1, "2026-12-02T10:00:00Z", "2026-12-02T10:05:00Z"),
    ))
    assert fas.ci_seconds(pr) == 600


def test_more_checks_than_one_request_returns_is_unmeasured():
    pr = _pr(1, "2026-12-01T00:00:00Z", commits=_checks((1, "2026-12-01T00:00:00Z", "2026-12-01T00:10:00Z")))
    contexts = pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]
    contexts["pageInfo"] = {"hasNextPage": True}
    assert fas.ci_seconds(pr) is None


def test_ci_still_running_or_absent_is_unmeasured_not_zero():
    running = _pr(1, "2026-12-01T00:00:00Z", commits=_checks((1, "2026-12-01T00:00:00Z", None)))
    assert fas.ci_seconds(running) is None
    assert fas.ci_seconds(_pr(2, "2026-12-01T00:00:00Z")) is None


def test_merge_times_are_medians_over_prs_merged_in_the_window(monkeypatch):
    queued = {"nodes": [{"createdAt": "2026-12-01T23:50:00Z"}]}
    row = _row(monkeypatch, prs=[
        _pr(3, "2026-12-01T22:00:00Z", merged="2026-12-02T00:00:00Z", timelineItems=queued),
        _pr(2, "2026-12-01T20:00:00Z", merged="2026-12-02T00:00:00Z"),
        _pr(1, "2026-12-01T00:00:00Z"),
    ])
    assert row["open_to_merge_seconds"] == 3 * 3600
    assert row["queue_to_merge_seconds"] == 600


def test_nothing_merged_leaves_the_merge_time_empty(monkeypatch):
    row = _row(monkeypatch, prs=[_pr(1, "2026-12-01T00:00:00Z")])
    assert row["open_to_merge_seconds"] is None
    assert fas.duration(None) == "–"


def test_paging_stops_past_the_window_and_rereads_the_first_page(monkeypatch):
    prs = [_pr(n, f"2026-12-0{n}T00:00:00Z") for n in (3, 2, 1)]
    prs += [_pr(90 - n, "2026-10-01T00:00:00Z") for n in range(6)]
    gh = _fake_gh(prs=prs, page_size=2)
    monkeypatch.setattr(fas, "_gh", gh)
    found, _ = fas.updated_since(fas.PR_FIELDS, "pullRequests", REPO, START)
    assert {pr["number"] for pr in found} >= {1, 2, 3}
    # Two pages reach past the window; then page one again, because a PR updated
    # while paging moves to the front and would otherwise be skipped.
    assert len(gh.calls) == 3
    assert "cursor=" not in gh.calls[-1]


def test_a_pr_updated_while_paging_is_still_found(monkeypatch):
    prs = [_pr(n, f"2026-12-0{n}T00:00:00Z") for n in (3, 2, 1)] + [_pr(9, "2026-11-28T00:00:00Z")]
    inner = _fake_gh(prs=prs, page_size=2)

    def gh(args, timeout=60):
        answer = inner(args, timeout)
        if len(inner.calls) == 1:
            prs.insert(0, prs.pop())  # PR 9 is updated after page one is read
        return answer

    monkeypatch.setattr(fas, "_gh", gh)
    found, _ = fas.updated_since(fas.PR_FIELDS, "pullRequests", REPO, START)
    assert 9 in {pr["number"] for pr in found}


def test_a_renamed_repository_is_an_error_not_another_repositorys_numbers(monkeypatch):
    monkeypatch.setattr(fas, "_gh", _fake_gh(name="Org/Beta"))
    with pytest.raises(GhError, match="identity"):
        fas.repository_activity(REPO, START, END)


def test_a_failed_repository_is_named_and_never_shown_as_zero(monkeypatch, capsys):
    good = _fake_gh()

    def gh(args, timeout=60):
        if "Broken" in " ".join(args):
            raise GhError("HTTP 403")
        return good(args, timeout)

    monkeypatch.setattr(fas, "_gh", gh)
    monkeypatch.setattr(fas.shutil, "which", lambda _: "/bin/gh")
    code = fas.main(["--repo", REPO, "--repo", "Org/Broken"])
    out = capsys.readouterr().out
    assert code == 1
    assert "NOT READ Org/Broken: HTTP 403" in out
    broken = next(line for line in out.splitlines() if line.startswith("| Broken"))
    assert "0" not in broken and "?" in broken
    assert "lower bounds" in out


def test_a_quiet_repository_is_named_rather_than_dropped(monkeypatch):
    monkeypatch.setattr(fas, "_gh", _fake_gh())
    out = fas.render(fas.collect([REPO], START, END))
    assert "No activity: Alpha." in out
    assert "Read 1 of 1 repositories." in out


def test_a_timeout_says_so_rather_than_quoting_the_query(monkeypatch):
    def gh(args, timeout=60):
        raise fas.subprocess.TimeoutExpired(["gh", "query=" + "x" * 500], timeout)

    monkeypatch.setattr(fas, "_gh", gh)
    assert fas.collect([REPO], START, END)["errors"] == {REPO: "timed out after 60s"}


def test_same_named_repositories_show_their_owner(monkeypatch):
    monkeypatch.setattr(fas, "repository_activity", lambda *a: {
        "prs": [], "prs_open_now": 0, "issues_open_now": 0, "issues": [],
        "branches_created": [{}], "branches_deleted": []})
    out = fas.render(fas.collect([REPO, "Other/Alpha", "Org/Beta"], START, END))
    assert "| Org/Alpha |" in out and "| Other/Alpha |" in out and "| Beta |" in out


def test_a_repository_spelled_differently_is_read_once(monkeypatch, capsys):
    monkeypatch.setattr(fas, "_gh", _fake_gh())
    monkeypatch.setattr(fas.shutil, "which", lambda _: "/bin/gh")
    assert fas.main(["--repo", REPO, "--also", REPO.lower()]) == 0
    assert "Read 1 of 1 repositories." in capsys.readouterr().out


def test_a_run_with_extra_repositories_does_not_replace_the_fleet_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(fas, "_gh", _fake_gh())
    monkeypatch.setattr(fas.shutil, "which", lambda _: "/bin/gh")
    monkeypatch.setattr(fas, "fleet_repository_identities", lambda: (REPO,))
    monkeypatch.setattr(fas, "DEFAULT_TSV_DIR", tmp_path)
    fas.main(["--also", "Org/Alpha"])
    assert not list(tmp_path.iterdir())
    fas.main([])
    assert list(tmp_path.glob("*.tsv"))


def test_a_subset_run_does_not_replace_the_fleet_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(fas, "_gh", _fake_gh())
    monkeypatch.setattr(fas.shutil, "which", lambda _: "/bin/gh")
    monkeypatch.setattr(fas, "DEFAULT_TSV_DIR", tmp_path / "default")
    assert fas.main(["--repo", REPO]) == 0
    assert not (tmp_path / "default").exists()
    assert fas.main(["--repo", REPO, "--tsv-dir", str(tmp_path / "chosen")]) == 0
    (snapshot,) = (tmp_path / "chosen").glob("*.tsv")
    header, line = snapshot.read_text(encoding="utf-8").splitlines()
    assert header.split("\t") == list(fas.TSV_COLUMNS)
    assert len(line.split("\t")) == len(fas.TSV_COLUMNS)


@pytest.mark.parametrize("seconds, text", [(40, "1m"), (600, "10m"), (5400, "1h 30m"), (190800, "2d 5h")])
def test_durations_read_at_a_glance(seconds, text):
    assert fas.duration(seconds) == text


def test_the_activity_query_covers_the_whole_window():
    # GitHub's "week" is measured back from the moment of the request, so a
    # seven-day window needs the next size up or it loses its first minutes.
    assert fas.activity_period(1) == "week"
    assert fas.activity_period(7) == "month"
    assert fas.activity_period(30) == "quarter"
