---
name: fleet-activity-status
description: "Report what the fleet got done over the last week (or any window up to 89 days) as one table: PRs opened, merged and closed, branches created and deleted, issues opened and closed, with CI time and merge time in their own columns. Use for weekly progress, work status, throughput, or \"what happened across the Mechs this week?\". For what is open right now use fleet-pr-status or fleet-issue-status; for goal and cycle counts use mech-progress-status."
metadata:
  category: cross-repo
  requires_database: false
  requires_internet: true
  version: 1.0.0
  tags: [fleet, progress, activity, weekly, pr, branches, issues, ci, read-only, reporting]
---

# Fleet activity status

Run from a current claw checkout. It reads GitHub and changes nothing there.

```bash
uv run python scripts/fleet_activity_status.py              # last seven days
uv run python scripts/fleet_activity_status.py --days 30
uv run python scripts/fleet_activity_status.py --also OWNER/REPO   # add work outside the manifest
uv run python scripts/fleet_activity_status.py --repo OWNER/REPO   # only this repository
uv run python scripts/fleet_activity_status.py --json       # every counted PR, issue and branch
```

Repositories come from the fleet manifest plus claw. Work also happens outside
it, so ask or check which other repositories matter to the reader, add them with
`--also`, and say in the report which ones you added.

## Reporting it

Give the table as printed, with the lines under it. Then say in two or three
sentences what stands out: where PRs are opened faster than they merge, where CI
fails or is slow, and which repositories had no activity.

Exit code 1 means a repository could not be read. It shows `?`, it is named under
the table, and the totals are lower bounds; say so rather than quoting them as final.

## What the numbers mean

- **One window.** All counts use the same UTC start and end, printed on top.
- **Opened, merged and closed are separate events.** A PR opened and merged this
  week counts in both columns. `PRs closed` means closed without merging. An issue
  closed and then reopened does not count as closed.
- **Branches** leave out the temporary ones a merge queue makes.
- **CI passed** is, of the PRs counted here whose checks finished, how many have
  every check green on their last commit.
- **CI time** is how long jobs ran in the slowest workflow on that commit. It leaves
  out merge-queue runs, earlier pushes, and the gap before a re-run.
- **Merge time** runs from opening to merging, so clearing a backlog of old PRs
  raises it. That is a sign of progress, not of slow merging.
- A dash means nothing to measure, never zero.

## Saved snapshot

Each fleet run writes `workspace/reports/fleet_activity_status_<days>d_<date>.tsv`
(gitignored), one row per repository, with open counts and merge-queue time added.
Columns are fixed, so weeks can be joined to show a trend. A run with a failed
repository is named `.partial.tsv`. `--repo` and `--also` runs are saved only with
`--tsv-dir`, so they cannot replace the fleet's snapshot.
