"""Mutation receipts for the cycle-status-export re-review fixes on PR #1302, 2026-11-30.

Issues #1317-#1322 (re-review of head e55c994; supervisor checked at 5669421).
For each case the listed fixed hunks are put back to the e55c994 behaviour (or,
where that behaviour no longer has a hunk, to a minimal undo of the fix), the
named tests run in a fresh pytest process and must fail, and the original bytes
are restored and verified by SHA-256. The selectors must pass before and after
every case. Supersedes cases M7-M9 of check_cycle_status_export_mutations_1302.py.

Inputs: this worktree's fixed sources (uncommitted). Outputs: JSON receipts at
--output; keep them under the ignored .temp/. Run without concurrent edits or
tests. No Git, network or GitHub operation is performed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "src/kg_microbe_progress/cycle_status.py"
SCHEMA = "src/kg_microbe_progress/schema/cycle-status-export.yaml"
TESTS = "tests/test_cycle_status_export.py::"


class Case(NamedTuple):
    name: str
    path: str
    hunks: list[tuple[str, str]]  # (fixed, reverted), each present exactly once
    selectors: list[str]


CASES = [
    Case("N1a #1317 stage-0 predecessor", SOURCE, [(
        "        final_stage = (LEGACY_LEDGER_STAGE_COUNT if ledger.get(\"schema_version\") == 1\n"
        "                       else len(stage_keys_for_version(subject_version)))\n"
        "        if (type(cycle) is not int or cycle < 1 or type(stage) is not int\n"
        "                or not 0 <= stage <= final_stage):",
        "        if (type(cycle) is not int or cycle < 1 or type(stage) is not int\n"
        "                or not 1 <= stage <= 7):")],
        [TESTS + "test_stage_zero_closure_predecessor_is_valid_state"]),
    Case("N1b #1317 per-version upper bound", SOURCE, [(
        "                or not 0 <= stage <= final_stage):",
        "                or not 0 <= stage <= 7):")],
        [TESTS + "test_stage_zero_closure_predecessor_is_valid_state"]),
    Case("N1c #1317 schema minimum", SCHEMA, [(
        "        description: 0 for a closure of adopted work before stage 1.\n"
        "        range: integer\n        required: true\n        minimum_value: 0\n",
        "        description: 0 for a closure of adopted work before stage 1.\n"
        "        range: integer\n        required: true\n        minimum_value: 1\n")],
        [TESTS + "test_stage_zero_closure_predecessor_is_valid_state"]),
    Case("N2a #1318 runtime resolve loop", SOURCE, [(
        "    try:\n        resolved = root.resolve()\n"
        "    except (OSError, RuntimeError) as error:  # RuntimeError: a symlink loop on Python < 3.13\n"
        "        raise ExportInputError(\"runtime must be an existing directory without symlink aliases\") from error\n"
        "    if resolved != root or not root.is_dir():",
        "    if root.resolve() != root or not root.is_dir():")],
        [TESTS + "test_symlink_loop_runtime_error_is_handled"]),
    Case("N2b #1318 row resolve loop", SOURCE, [(
        "    except (ProgressError, OSError, RuntimeError):  # RuntimeError: a symlink loop on Python < 3.13\n",
        "    except (ProgressError, OSError):\n")],
        [TESTS + "test_symlink_loop_runtime_error_is_handled"]),
    Case("N2c #1318 manifest message", SOURCE, [(
        "        manifest = _load_manifest(args.manifest)\n",
        "        manifest = load_fleet_manifest(args.manifest)\n")],
        [TESTS + "test_manifest_load_error_names_only_the_file"]),
    Case("N2d #1318 manifest resolve loop", SOURCE, [(
        "    except (ValueError, OSError, RuntimeError) as error:\n        name = Path(path).name",
        "    except (ValueError, OSError) as error:\n        name = Path(path).name")],
        [TESTS + "test_symlink_loop_runtime_error_is_handled"]),
    Case("N3a #1319 no content comparison", SOURCE, [(
        "        if pins != {loaded}:", "        if not pins:")],
        [TESTS + "test_runtime_manifest_pin_is_compared_by_content"]),
    Case("N3b #1319 e55c994 presence rule", SOURCE, [(
        "        if pins != {loaded}:", "        if pins:")],
        [TESTS + "test_runtime_manifest_pin_is_compared_by_content"]),
    Case("N3c #1319 relative pin", SOURCE, [(
        "            if not isinstance(pin, str) or not Path(pin).is_absolute():",
        "            if not isinstance(pin, str):")],
        [TESTS + "test_runtime_manifest_pin_is_compared_by_content"]),
    Case("N4 #1320 goal-tied supersession", SOURCE, [
        ("def _latest_tick(status: dict[str, Any] | None, observed: datetime,\n",
         "def _latest_tick(status: dict[str, Any] | None, cycle: int, stage: int, observed: datetime,\n"),
        ("    if updated <= observed:\n        return None\n",
         "    goal = (status.get(\"cycle\"), status.get(\"stage\"))\n"
         "    if (any(type(value) is not int for value in goal) or goal != (cycle, stage)) and updated <= observed:\n"
         "        return None\n"),
        ("    latest = _latest_tick(status_file, observed, now)",
         "    latest = _latest_tick(status_file, cycle, stage, observed, now)"),
    ], [TESTS + "test_latest_tick_is_tied_to_the_ledger_goal"]),
    Case("N5a #1321 unsupervised key is an input error", SOURCE, [(
        "        warnings.update(f\"requested_key_unsupervised:{key}\" for key in allowed - present)\n",
        "        if allowed - present:\n"
        "            raise ExportInputError(\"requested repository key has no row in the given runtimes\")\n")],
        [TESTS + "test_requested_repository_key_without_a_row_warns_and_keeps_rows"]),
    Case("N5b #1321 zero rows exit 0", SOURCE, [(
        "    if not rows:\n"
        "        # A document without a row describes no goal cycle, so it never exits 0.\n"
        "        warnings.add(\"no_rows_selected\")\n", "")],
        [TESTS + "test_public_projection_never_falls_back_to_full_fleet",
         TESTS + "test_public_and_key_projections_scope_runs_and_run_warnings",
         TESTS + "test_requested_repository_key_without_a_row_warns_and_keeps_rows"]),
    Case("N5c #1321 public-excluded key", SOURCE, [(
        "        if excluded:\n", "        if False:\n")],
        [TESTS + "test_requested_repository_key_without_a_row_warns_and_keeps_rows"]),
    Case("N5d #1321 schema warning branches", SCHEMA, [(
        "(?:/[a-z][a-z0-9_-]*)?|(requested_key_unsupervised):[a-z][a-z0-9_-]*|(no_rows_selected))$",
        "(?:/[a-z][a-z0-9_-]*)?)$")],
        [TESTS + "test_requested_repository_key_without_a_row_warns_and_keeps_rows",
         TESTS + "test_enum_constants_match_schema"]),
    Case("N6a #1322 unresolved walk", SOURCE, [(
        "    for candidate in (target, *target.parents):",
        "    for candidate in (output, *output.parents, target, *target.parents):")],
        [TESTS + "test_output_guard_checks_the_resolved_path_it_writes"]),
    Case("N6b #1322 writer gets the unresolved path", SOURCE, [(
        "            output = refuse_output_inside_runtime(Path(args.output).absolute(), args.runtime)\n",
        "            output = Path(args.output).absolute()\n"
        "            refuse_output_inside_runtime(output, args.runtime)\n")],
        [TESTS + "test_output_guard_checks_the_resolved_path_it_writes"]),
]


def pytest(selectors: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *selectors],
                          cwd=ROOT, text=True, capture_output=True, check=False)


def summary(result: subprocess.CompletedProcess[str]) -> str:
    lines = result.stdout.strip().splitlines()
    return lines[-1] if lines else ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipts = []
    for case in CASES:
        path = ROOT / case.path
        original = path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        text = original.decode()
        for fixed, _ in case.hunks:
            if text.count(fixed) != 1:
                raise SystemExit(f"{case.name}: a fixed hunk is not present exactly once")
        mutated = text
        for fixed, reverted in case.hunks:
            mutated = mutated.replace(fixed, reverted)
        green = pytest(case.selectors)
        try:
            path.write_bytes(mutated.encode())
            red = pytest(case.selectors)
        finally:
            path.write_bytes(original)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"{case.name}: source bytes were not restored")
        again = pytest(case.selectors)
        receipts.append({"case": case.name, "file": case.path, "selectors": case.selectors,
                         "green_before": [green.returncode, summary(green)],
                         "red_reverted": [red.returncode, summary(red)],
                         "green_after": [again.returncode, summary(again)]})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipts, indent=2) + "\n")
    failures = [item["case"] for item in receipts
                if item["green_before"][0] or not item["red_reverted"][0] or item["green_after"][0]]
    print(json.dumps({"cases": len(receipts), "failures": failures}))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
