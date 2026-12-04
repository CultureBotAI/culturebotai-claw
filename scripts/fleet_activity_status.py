#!/usr/bin/env python3
"""Report what moved across claw and the Mechs in the last N days.

    python scripts/fleet_activity_status.py [--days 7] [--json]
                                            [--also OWNER/REPO] [--repo OWNER/REPO]

The other fleet reports say what is open now. This one says what happened: PRs
opened, merged and closed, branches created and deleted, issues opened and
closed, how long CI took, and how long merging took. One row per repository.

Every count uses one UTC window fixed when the run starts. A repository that
cannot be read shows `?` and is named below the table, never counted as quiet.

Exit codes: 0 complete report, 1 one or more repositories could not be read,
and 2 bad usage or `gh` unavailable.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import shutil
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _fleet_common import (  # noqa: E402
    DEFAULT_TSV_DIR,
    GhError,
    _cell,
    _gh,
    fleet_repository_identities,
    write_snapshot_tsv,
)

from kg_microbe_fleet import FleetManifestError  # noqa: E402

PR_FIELDS = """
number title url state createdAt mergedAt closedAt updatedAt
timelineItems(last:1,itemTypes:[ADDED_TO_MERGE_QUEUE_EVENT]){
  nodes{ ... on AddedToMergeQueueEvent { createdAt } }
}
commits(last:1){ nodes{ commit{ statusCheckRollup{ state contexts(first:100){ pageInfo{ hasNextPage } nodes{
  __typename ... on CheckRun { startedAt completedAt conclusion checkSuite{ databaseId } }
} } } } } }
"""
ISSUE_FIELDS = "number title url state createdAt closedAt updatedAt"

COUNTS = (
    "prs_opened", "prs_merged", "prs_closed_unmerged", "prs_open_now",
    "branches_created", "branches_deleted",
    "issues_opened", "issues_closed", "issues_open_now",
)
TIMES = ("ci_seconds", "open_to_merge_seconds", "queue_to_merge_seconds")

#: Fixed and ordered, so snapshots from different weeks diff and concatenate
#: cleanly; append new columns at the end rather than inserting.
TSV_COLUMNS = ("window_start_utc", "window_end_utc", "repo", *COUNTS, "ci_passed", "ci_finished", *TIMES)

#: What the table shows. The rest is in the snapshot and the lines below it.
TABLE = {
    "PRs opened": "prs_opened", "PRs merged": "prs_merged", "PRs closed": "prs_closed_unmerged",
    "Branches created": "branches_created", "Branches deleted": "branches_deleted",
    "Issues opened": "issues_opened", "Issues closed": "issues_closed",
}
HEADERS = ("Repository", *TABLE, "CI passed", "CI time", "Merge time")

#: A merge queue creates and deletes one of these per attempt; nobody's work.
QUEUE_REF = "refs/heads/gh-readonly-queue/"


def _time(value: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def _seconds(start: str, end: str) -> float:
    return (_time(end) - _time(start)).total_seconds()


def updated_since(
    fields: str, kind: str, repository: str, start: _dt.datetime
) -> tuple[list[dict], int]:
    """Every PR or issue updated since `start`, and how many are open now.

    Opening, merging and closing all update an item, so this is a superset of
    the window's events. An item updated while paging moves to the front, past
    the cursor, so a read of several pages ends by reading the first one again.
    """
    owner, name = repository.split("/", 1)
    query = (
        "query($owner:String!,$name:String!,$cursor:String){ repository(owner:$owner,name:$name){"
        f" nameWithOwner open:{kind}(states:OPEN){{ totalCount }}"
        f" items:{kind}(first:{25 if kind == 'pullRequests' else 100},after:$cursor,"
        "orderBy:{field:UPDATED_AT,direction:DESC}){"
        f" pageInfo{{ hasNextPage endCursor }} nodes{{ {fields} }} }} }} }}"
    )

    def page(cursor: str | None) -> dict:
        args = ["api", "graphql", "-f", f"query={query}", "-f", f"owner={owner}", "-f", f"name={name}"]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        found = (json.loads(_gh(args)).get("data") or {}).get("repository") or {}
        if found.get("nameWithOwner", "").casefold() != repository.casefold():
            raise GhError(f"repository identity mismatch: asked for {repository}")
        return found

    items: dict[int, dict] = {}
    cursor = None
    while True:
        result = page(cursor)
        nodes = result["items"]["nodes"]
        items.update((node["number"], node) for node in nodes)
        more = result["items"]["pageInfo"]
        if not more["hasNextPage"] or _time(nodes[-1]["updatedAt"]) < start:
            break
        cursor = more["endCursor"]
    if cursor:
        result = page(None)
        items.update((node["number"], node) for node in result["items"]["nodes"])
    return list(items.values()), result["open"]["totalCount"]


def activity_period(days: int) -> str:
    """The smallest GitHub activity period that is longer than the window."""
    return "week" if days < 7 else "month" if days < 28 else "quarter"


def branch_events(repository: str, kind: str, start: _dt.datetime, end: _dt.datetime) -> list[dict]:
    pages = json.loads(_gh([
        "api", "--paginate", "--slurp",
        f"repos/{repository}/activity?activity_type={kind}"
        f"&time_period={activity_period((end - start).days)}&per_page=100",
    ], timeout=180))
    return [
        {"branch": event["ref"].removeprefix("refs/heads/"), "at": event["timestamp"]}
        for page in pages for event in page
        if not event["ref"].startswith(QUEUE_REF) and start <= _time(event["timestamp"]) <= end
    ]


def _rollup(pr: dict) -> dict:
    nodes = pr["commits"]["nodes"]
    return (nodes[0]["commit"]["statusCheckRollup"] if nodes else None) or {}


def busy_seconds(runs: list[tuple[_dt.datetime, _dt.datetime]]) -> float:
    """Time when at least one job ran. A re-run leaves a gap that is not counted."""
    total, until = 0.0, None
    for start, end in sorted(runs):
        begin = max(start, until) if until else start
        total += max(0.0, (end - begin).total_seconds())
        until = max(end, until) if until else end
    return total


def ci_seconds(pr: dict) -> float | None:
    """How long the slowest workflow ran on the PR's last commit.

    Measured per workflow (check suite), because workflows run side by side and
    one triggered again days later would stretch a span taken across all of
    them. None while anything still runs, or when there are too many checks to
    read in one request.
    """
    contexts = _rollup(pr).get("contexts") or {}
    if (contexts.get("pageInfo") or {}).get("hasNextPage"):
        return None
    suites: dict[int, list[tuple[_dt.datetime, _dt.datetime]]] = {}
    for check in contexts.get("nodes") or []:
        if check["__typename"] != "CheckRun" or check["conclusion"] == "SKIPPED":
            continue
        if not (check["startedAt"] and check["completedAt"]):
            return None
        suites.setdefault(check["checkSuite"]["databaseId"], []).append(
            (_time(check["startedAt"]), _time(check["completedAt"]))
        )
    return max((busy_seconds(runs) for runs in suites.values()), default=None)


def repository_activity(repository: str, start: _dt.datetime, end: _dt.datetime) -> dict:
    """Every counted event in one repository, so each number can be traced."""

    def inside(value: str | None) -> bool:
        return value is not None and start <= _time(value) <= end

    prs, prs_open = updated_since(PR_FIELDS, "pullRequests", repository, start)
    issues, issues_open = updated_since(ISSUE_FIELDS, "issues", repository, start)
    rows = []
    for pr in prs:
        opened, merged = inside(pr["createdAt"]), inside(pr["mergedAt"])
        closed = pr["state"] == "CLOSED" and inside(pr["closedAt"])  # a merged PR is MERGED
        if not (opened or merged or closed):
            continue
        queued = [event["createdAt"] for event in pr["timelineItems"]["nodes"]]
        rows.append({
            "number": pr["number"], "title": pr["title"], "url": pr["url"],
            "opened": opened, "merged": merged, "closed_unmerged": closed,
            "ci_state": _rollup(pr).get("state"),
            "ci_seconds": ci_seconds(pr),
            "open_to_merge_seconds": _seconds(pr["createdAt"], pr["mergedAt"]) if merged else None,
            "queue_to_merge_seconds": _seconds(queued[0], pr["mergedAt"]) if merged and queued else None,
        })
    issue_rows = [
        {"number": issue["number"], "title": issue["title"], "url": issue["url"],
         "opened": inside(issue["createdAt"]),
         "closed": issue["state"] == "CLOSED" and inside(issue["closedAt"])}
        for issue in issues
    ]
    return {
        "prs": rows, "prs_open_now": prs_open, "issues_open_now": issues_open,
        "issues": [issue for issue in issue_rows if issue["opened"] or issue["closed"]],
        "branches_created": branch_events(repository, "branch_creation", start, end),
        "branches_deleted": branch_events(repository, "branch_deletion", start, end),
    }


def summarize(activities: list[dict]) -> dict:
    """Counts and medians over one repository, or over all of them at once."""
    prs = [pr for activity in activities for pr in activity["prs"]]
    issues = [issue for activity in activities for issue in activity["issues"]]
    states = [pr["ci_state"] for pr in prs]
    row: dict = {
        "prs_opened": sum(pr["opened"] for pr in prs),
        "prs_merged": sum(pr["merged"] for pr in prs),
        "prs_closed_unmerged": sum(pr["closed_unmerged"] for pr in prs),
        "prs_open_now": sum(activity["prs_open_now"] for activity in activities),
        "branches_created": sum(len(activity["branches_created"]) for activity in activities),
        "branches_deleted": sum(len(activity["branches_deleted"]) for activity in activities),
        "issues_opened": sum(issue["opened"] for issue in issues),
        "issues_closed": sum(issue["closed"] for issue in issues),
        "issues_open_now": sum(activity["issues_open_now"] for activity in activities),
        "ci_passed": states.count("SUCCESS"),
        "ci_finished": sum(state in ("SUCCESS", "FAILURE", "ERROR") for state in states),
    }
    for key in TIMES:
        values = [pr[key] for pr in prs if pr[key] is not None]
        row[key] = statistics.median(values) if values else None
    return row


def collect(repositories: list[str], start: _dt.datetime, end: _dt.datetime) -> dict:
    """Read every repository; one that fails is recorded and left out of totals."""

    def read(repository: str) -> dict | str:
        try:
            return repository_activity(repository, start, end)
        except subprocess.TimeoutExpired as exc:
            return f"timed out after {exc.timeout:.0f}s"
        except (GhError, ValueError, KeyError, TypeError) as exc:
            return " ".join(str(exc).split())[:200] or type(exc).__name__

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = dict(zip(repositories, pool.map(read, repositories)))
    return {
        "window": {"start_utc": start.isoformat(), "end_utc": end.isoformat()},
        "repositories": {name: result for name, result in results.items() if isinstance(result, dict)},
        "errors": {name: result for name, result in results.items() if isinstance(result, str)},
    }


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 24 * 60:
        return f"{minutes // 60}h {minutes % 60}m"
    return f"{minutes // 1440}d {minutes % 1440 // 60}h"


def render(data: dict) -> str:
    short = [name.split("/")[1].casefold() for name in [*data["repositories"], *data["errors"]]]

    def label(name: str) -> str:
        own = name.split("/")[1]
        return name if short.count(own.casefold()) > 1 else own

    def line(name: str, row: dict) -> str:
        passed = f"{row['ci_passed']}/{row['ci_finished']}" if row["ci_finished"] else "–"
        cells = [name, *(str(row[key]) for key in TABLE.values()), passed,
                 duration(row["ci_seconds"]), duration(row["open_to_merge_seconds"])]
        return "| " + " | ".join(cells) + " |"

    rows = {name: summarize([activity]) for name, activity in data["repositories"].items()}
    quiet = [name for name, row in rows.items() if not any(row[key] for key in TABLE.values())]
    order = sorted(set(rows) - set(quiet), key=lambda name: (
        -rows[name]["prs_merged"], -rows[name]["prs_opened"], -rows[name]["issues_closed"], name,
    ))
    total = summarize(list(data["repositories"].values()))
    window = data["window"]
    out = [
        f"Fleet activity, {window['start_utc'][:16]} to {window['end_utc'][:16]} UTC", "",
        "| " + " | ".join(HEADERS) + " |",
        "|---|" + "---:|" * (len(HEADERS) - 1),
        *(line(label(name), rows[name]) for name in order),
        *("| " + " | ".join([label(name), *["?"] * (len(HEADERS) - 1)]) + " |" for name in data["errors"]),
        line("**Total**", total),
        "",
        "Times are medians. CI time is the slowest workflow on a PR's last commit. Merge time runs from"
        " opening to merging, for PRs merged in the window. PRs closed excludes merged ones.",
        f"Open now: {total['prs_open_now']} PRs, {total['issues_open_now']} issues."
        f" Time spent in a merge queue: {duration(total['queue_to_merge_seconds'])}.",
        f"Read {len(rows)} of {len(rows) + len(data['errors'])} repositories.",
    ]
    if quiet:
        out.append("No activity: " + ", ".join(label(name) for name in quiet) + ".")
    out += [f"NOT READ {name}: {error}" for name, error in data["errors"].items()]
    if data["errors"]:
        out.append("The totals are lower bounds.")
    return "\n".join(out)


def tsv_rows(data: dict) -> list[dict]:
    """One row per repository read. An unmeasured time is empty, never 0."""
    window = data["window"]
    return [
        {key: _cell(value) for key, value in {
            "window_start_utc": window["start_utc"], "window_end_utc": window["end_utc"],
            "repo": name, **summarize([activity]),
        }.items()}
        for name, activity in data["repositories"].items()
    ]


def _identity(value: str) -> str:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", value):
        raise argparse.ArgumentTypeError("expected OWNER/REPO")
    return value


def _days(value: str) -> int:
    if not value.isdigit() or not 1 <= int(value) <= 89:
        raise argparse.ArgumentTypeError("expected 1 to 89")
    return int(value)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fleet_activity_status")
    ap.add_argument("--days", type=_days, default=7, help="length of the window (default 7)")
    ap.add_argument("--repo", type=_identity, action="append", help="report only this repository (repeatable)")
    ap.add_argument("--also", type=_identity, action="append", default=[],
                    help="add a repository outside the fleet manifest (repeatable)")
    ap.add_argument("--json", action="store_true", help="every counted PR, issue and branch")
    ap.add_argument("--tsv-dir", type=Path, help="where to write the snapshot (default workspace/reports)")
    ap.add_argument("--no-tsv", action="store_true")
    args = ap.parse_args(argv)
    if shutil.which("gh") is None:
        print("gh is not installed", file=sys.stderr)
        return 2
    try:
        fleet = args.repo or list(fleet_repository_identities())
    except FleetManifestError as exc:
        print(f"fleet manifest: {exc}", file=sys.stderr)
        return 2

    end = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
    chosen: dict[str, str] = {}
    for name in (*fleet, *args.also):  # GitHub names ignore capitalization
        chosen.setdefault(name.casefold(), name)
    data = collect(list(chosen.values()), end - _dt.timedelta(days=args.days), end)
    print(json.dumps(data, indent=2) if args.json else render(data))

    # Anything but the plain fleet must not replace the day's fleet snapshot, so
    # it is saved only where the caller says.
    tsv_dir = args.tsv_dir or (None if args.repo or args.also else DEFAULT_TSV_DIR)
    if tsv_dir and not args.no_tsv:
        path = write_snapshot_tsv(
            f"fleet_activity_status_{args.days}d", TSV_COLUMNS, tsv_rows(data),
            tsv_dir, data["window"]["end_utc"], not data["errors"],
        )
        print(f"wrote {path}", file=sys.stderr)
    return 1 if data["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
