"""Parse every timestamp cycle-status-export emits under Python 3.9 (#1314, PR #1302), 2026-11-30.

--emit OUT, with the project's interpreter: build one synthetic runtime (test
fixtures, a disposable temporary directory) whose inputs use 'Z', non-UTC
offsets and 1-, 2-, 3- and 6-digit fractions, and write its export to OUT.
--check IN, with a Python 3.9 interpreter: datetime.fromisoformat every
Timestamp field and print the interpreter version and the count; exit 1 on any
failure. Outputs: the export JSON at OUT (keep it under the ignored .temp/).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

FIELDS = {"exported_at", "observed_at", "heartbeat_at", "frozen_at", "started_at", "ended_at",
          "evidence_at"}


def timestamps(value, key=None):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from timestamps(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from timestamps(item, key)
    elif isinstance(value, str) and key in FIELDS:
        yield value


def emit(output: Path) -> None:
    import tempfile

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "tests"))
    import test_cycle_status_export as t

    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch).resolve()  # the export refuses symlinked runtime paths
        runtime = t.make_runtime(base, heartbeat="2026-11-30T05:05:00.25Z")
        t.make_ledger(base, runtime, stage=2, observed="2026-11-30T06:05:00.5+01:00",
                      completed_stages=[t.closure(1, 1, stage_key="open_issue_triage",
                                                  evidence=t.triage_evidence(2),
                                                  verified_at="2026-11-30T05:01:00.123Z")])
        t.write_status(runtime, updated="2026-11-30T05:05:00.000001+00:00")
        document, _ = t.export(runtime, now="2026-11-30T05:10:00.5+00:00")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")


def check(source: Path) -> int:
    values = list(timestamps(json.loads(source.read_text())))
    failures = []
    for value in values:
        try:
            datetime.fromisoformat(value)
        except ValueError:
            failures.append(value)
    print(json.dumps({"python": sys.version.split()[0], "timestamps": len(values),
                      "distinct": sorted(set(values)), "failures": failures}))
    return 1 if failures or not values else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--emit", type=Path)
    mode.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.emit is not None:
        emit(args.emit)
        return 0
    return check(args.check)


if __name__ == "__main__":
    sys.exit(main())
