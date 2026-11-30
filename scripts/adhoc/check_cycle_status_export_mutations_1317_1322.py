"""Mutation receipts for the cycle-status-export re-review fixes on PR #1302, 2026-11-30.

Issues #1317-#1322 (re-review of head e55c994; supervisor checked at 5669421).
For each case the listed fixed hunks are put back to the e55c994 behaviour (or,
where that behaviour no longer has a hunk, to a minimal undo of the fix), the
named tests run in a fresh pytest process and must fail, and the original bytes
are restored and verified by SHA-256. The selectors must pass before and after
every case. Supersedes cases M7-M9 of check_cycle_status_export_mutations_1302.py.

Since the final review of 87736d4 (#1332) the script never rewrites a tracked
file: it copies the working tree of the checkout it lives in to a disposable
temporary directory, runs every case there, and deletes the copy; a killed run
leaves only that directory behind. A reverted hunk counts as caught only when
pytest exits 1 (a test failure, never a collection or usage error).

Inputs: the working tree of this checkout, read only (the fixes it checks are
committed on the PR branch). Outputs: JSON receipts at --output (keep them under
the ignored .temp/) and a one-line JSON summary on stdout. No Git, network or
GitHub operation is performed. Run from the checkout root:
  uv run --frozen --extra dev python scripts/adhoc/check_cycle_status_export_mutations_1317_1322.py \
    --output .temp/<name>.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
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
    # Re-anchored after #1328, which keeps an older tick that agrees with the
    # ledger on cycle, stage, phase and reason: the e55c994 behaviour is
    # agreement on the goal alone.
    Case("N4 #1320 goal-tied supersession", SOURCE, [(
        "    tick = (status.get(\"cycle\"), status.get(\"stage\"), status.get(\"phase\"), "
        "decision.get(\"reason\"))\n"
        "    saved = (cycle, stage, ledger.get(\"phase\"), ledger.get(\"blocked_reason\"))\n",
        "    tick = (status.get(\"cycle\"), status.get(\"stage\"))\n"
        "    saved = (cycle, stage)\n")],
        [TESTS + "test_latest_tick_is_tied_to_the_ledger_goal"]),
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



# Not copied: VCS metadata, the virtualenv (the running interpreter is used),
# ignored session state and caches.
IGNORED = (".git", ".venv", ".temp", "workspace", "__pycache__", ".mypy_cache",
           ".pytest_cache", ".ruff_cache", "node_modules")


def environment(tree: Path) -> dict[str, str]:
    env = dict(os.environ)
    # The copy's sources come first, ahead of the checkout's editable install.
    env["PYTHONPATH"] = os.pathsep.join([str(tree / "src"), str(tree)])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def check_imports(tree: Path, env: dict[str, str]) -> None:
    probe = subprocess.run(
        [sys.executable, "-c", "import kg_microbe_progress.cycle_status as m; print(m.__file__)"],
        cwd=tree, env=env, text=True, capture_output=True, check=True)
    if not Path(probe.stdout.strip()).resolve().is_relative_to(tree.resolve()):
        raise SystemExit("the copy's sources are not the ones imported; refusing to continue")


def pytest(tree: Path, env: dict[str, str], selectors: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *selectors],
                          cwd=tree, env=env, text=True, capture_output=True, check=False)


def summary(result: subprocess.CompletedProcess[str]) -> str:
    lines = result.stdout.strip().splitlines()
    return lines[-1] if lines else ""


def run(tree: Path) -> list[dict[str, object]]:
    env = environment(tree)
    check_imports(tree, env)
    receipts: list[dict[str, object]] = []
    for case in CASES:
        path = tree / case.path
        original = path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        text = original.decode()
        for fixed, _ in case.hunks:
            if text.count(fixed) != 1:
                raise SystemExit(f"{case.name}: a fixed hunk is not present exactly once")
        mutated = text
        for fixed, reverted in case.hunks:
            mutated = mutated.replace(fixed, reverted)
        green = pytest(tree, env, case.selectors)
        try:
            path.write_bytes(mutated.encode())
            red = pytest(tree, env, case.selectors)
        finally:
            path.write_bytes(original)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"{case.name}: source bytes were not restored in the copy")
        again = pytest(tree, env, case.selectors)
        receipts.append({"case": case.name, "file": case.path, "selectors": case.selectors,
                         "green_before": [green.returncode, summary(green)],
                         "red_reverted": [red.returncode, summary(red)],
                         "green_after": [again.returncode, summary(again)]})
    return receipts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="cycle-status-mutations-") as scratch:
        tree = Path(scratch) / "tree"
        shutil.copytree(ROOT, tree, symlinks=True, ignore=shutil.ignore_patterns(*IGNORED))
        receipts = run(tree)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipts, indent=2) + "\n")
    # Caught means pytest exit 1, a test failure; 2-5 are collection or usage errors.
    failures = [item["case"] for item in receipts
                if item["green_before"][0] != 0 or item["red_reverted"][0] != 1  # type: ignore[index]
                or item["green_after"][0] != 0]  # type: ignore[index]
    print(json.dumps({"cases": len(receipts), "failures": failures}))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
