"""Mutation receipts for the cycle-status-export review fixes on PR #1302, 2026-11-30.

Issues #1305-#1315 (review of head 861c237). For each case one fixed hunk is put
back to its 861c237 behaviour, the named tests run in a fresh pytest process and
must fail, and the original bytes are restored and verified by SHA-256. The
selectors must pass before and after every case.

Re-anchored after the re-review of e55c994 (#1317-#1322): M2 and M5a follow the
current source; M7-M9 (#1311-#1313) were superseded by #1319-#1321 and their
cases live in check_cycle_status_export_mutations_1317_1322.py.

Since the final review of 87736d4 (#1332) the script never rewrites a tracked
file: it copies the working tree of the checkout it lives in to a disposable
temporary directory, runs every case there, and deletes the copy; a killed run
leaves only that directory behind. A reverted hunk counts as caught only when
pytest exits 1 (a test failure, never a collection or usage error).

Inputs: the working tree of this checkout, read only (the fixes it checks are
committed on the PR branch). Outputs: JSON receipts at --output (keep them under
the ignored .temp/) and a one-line JSON summary on stdout. No Git, network or
GitHub operation is performed. Run from the checkout root:
  uv run --frozen --extra dev python scripts/adhoc/check_cycle_status_export_mutations_1302.py \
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


class Case(NamedTuple):
    name: str
    path: str
    fixed: str
    reverted: str
    selectors: list[str]


CASES = [
    Case("M1 #1305", "src/kg_microbe_progress/cycle_status.py",
         "NO_CHANGE_EXEMPT_STEPS = frozenset({\n    \"commit_and_push_pr\", \"make_issues\", \"address_issues\", \"independent_rereview\",\n    \"verify_checks\", \"merge\", \"delete_branch.remote\", \"delete_branch.local\", \"delete_worktree\",\n})",
         "NO_CHANGE_EXEMPT_STEPS = frozenset({*REMOTE_STEPS, \"delete_branch.local\", \"delete_worktree\"})",
         ["tests/test_cycle_status_export.py::test_no_change_predecessor_keeps_the_steps_validate_receipt_requires"]),
    Case("M2 #1306", "src/kg_microbe_progress/cycle_status.py",
         "            output = refuse_output_inside_runtime(Path(args.output).absolute(), args.runtime)\n",
         "            output = Path(args.output).absolute()\n            resolved = output.resolve()\n            for runtime in args.runtime:\n                if resolved.is_relative_to(Path(runtime).absolute().resolve()):\n                    raise ExportInputError(\"output must not be inside a supervisor runtime\")\n",
         ["tests/test_cycle_status_export.py::test_output_guard_compares_directory_identity_not_spelling","tests/test_cycle_status_export.py::test_output_guard_refuses_case_variant_runtime_path"]),
    Case("M2b #1306 missing runtime", "src/kg_microbe_progress/cycle_status.py",
         "        try:\n            info = os.stat(Path(runtime).absolute())\n        except OSError as error:\n            raise ExportInputError(\"runtime must be an existing directory without symlink aliases\") from error\n",
         "        info = os.stat(Path(runtime).absolute())\n",
         ["tests/test_cycle_status_export.py::test_error_messages_carry_no_paths_or_config_keys"]),
    Case("M3 #1307", "src/kg_microbe_progress/cycle_status.py",
         "    visible = [run for run in runs\n               if any(target[\"repository_key\"] in allowed for target in run.targets)]",
         "    visible = runs",
         ["tests/test_cycle_status_export.py::test_public_and_key_projections_scope_runs_and_run_warnings"]),
    Case("M4 #1308", "src/kg_microbe_progress/cycle_status.py",
         "    elif local[3][\"reason\"] == \"durability_alert\":\n        warnings.add(f\"durability_alert:{scope_tag}\")\n    elif local[3][\"status\"] != \"verified\":\n        # not_observed, not_collected, durability_unknown or durability_invalid:\n        # nothing was found wrong, but nothing was verified either.\n        warnings.add(f\"durability_unverified:{scope_tag}\")",
         "    elif local[3][\"status\"] != \"verified\":\n        warnings.add(f\"durability_alert:{scope_tag}\")",
         ["tests/test_cycle_status_export.py::test_durability_alert_only_for_a_real_alert"]),
    Case("M5a #1309 row scope", "src/kg_microbe_progress/cycle_status.py",
         "    try:\n        # Every filesystem look at the row is row-scoped: an unreadable target\n        # directory must not abort the sibling rows (or print its path).\n        if _exists(row_dir) and (row_dir.resolve() != row_dir or not row_dir.is_dir()):\n            return _row_skeleton(key, run.key, \"state_invalid\", \"unreadable_ledger\")\n        if not _exists(row_dir / \"ledger.json\"):\n            return _row_skeleton(key, run.key, \"not_initialized\", \"ledger_absent\")\n        ledger = read_json(row_dir / \"ledger.json\")\n    except (ProgressError, OSError, RuntimeError):  # RuntimeError: a symlink loop on Python < 3.13",
         "    if _exists(row_dir) and (row_dir.resolve() != row_dir or not row_dir.is_dir()):\n        return _row_skeleton(key, run.key, \"state_invalid\", \"unreadable_ledger\")\n    if not _exists(row_dir / \"ledger.json\"):\n        return _row_skeleton(key, run.key, \"not_initialized\", \"ledger_absent\")\n    try:\n        ledger = read_json(row_dir / \"ledger.json\")\n    except ProgressError:",
         ["tests/test_cycle_status_export.py::test_unreadable_target_directory_is_row_scoped"]),
    Case("M5b #1309 overflow", "src/kg_microbe_progress/cycle_status.py",
         "    try:\n        # Every caller later emits the value in UTC; a parseable time whose UTC\n        # form is out of range must fail here, where each caller maps ValueError.\n        result.astimezone(timezone.utc)\n    except OverflowError as error:\n        raise ValueError(\"timestamp is outside the representable UTC range\") from error\n    return result",
         "    return result",
         ["tests/test_cycle_status_export.py::test_corrupt_ledger_variants_are_row_scoped_state_invalid[observation_overflows_utc]","tests/test_cycle_status_export.py::test_out_of_range_times_are_input_errors_not_tracebacks"]),
    Case("M5c #1309 strict int", "src/kg_microbe_progress/cycle_status.py",
         "        not isinstance(item, dict) or type(item.get(\"stage\")) is not int for item in stages",
         "        not isinstance(item, dict) for item in stages",
         ["tests/test_cycle_status_export.py::test_corrupt_ledger_variants_are_row_scoped_state_invalid[bool_stage_in_plan]","tests/test_cycle_status_export.py::test_corrupt_ledger_variants_are_row_scoped_state_invalid[float_stage_in_plan]"]),
    Case("M5d #1309 key echo", "src/kg_microbe_progress/cycle_status.py",
         "raise ExportInputError(\"runtime target is unknown to the fleet manifest\")",
         "raise ExportInputError(f\"runtime target is unknown to the fleet manifest: {key}\")",
         ["tests/test_cycle_status_export.py::test_error_messages_carry_no_paths_or_config_keys"]),
    Case("M5e #1309 path redaction", "src/kg_microbe_progress/cycle_status.py",
         "print(f\"error: {_error_text(error)}\", file=sys.stderr)",
         "print(f\"error: {error}\", file=sys.stderr)",
         ["tests/test_cycle_status_export.py::test_error_messages_carry_no_paths_or_config_keys"]),
    Case("M5f #1309 status scope", "src/kg_microbe_progress/cycle_status.py",
         "    try:\n        if not _exists(path):\n            return None\n        status = read_json(path)\n        _parse_time(status.get(\"updated_at\"))\n    except (ProgressError, ValueError, OSError) as error:",
         "    if not _exists(path):\n        return None\n    try:\n        status = read_json(path)\n        _parse_time(status.get(\"updated_at\"))\n    except (ProgressError, ValueError) as error:",
         ["tests/test_cycle_status_export.py::test_unreadable_status_or_scope_is_row_scoped[status.json]"]),
    Case("M5g #1309 scope read", "src/kg_microbe_progress/cycle_status.py",
         "    try:\n        if not _exists(path):\n            return \"absent\", None\n        return \"present\", read_json(path)\n    except (ProgressError, OSError):",
         "    if not _exists(path):\n        return \"absent\", None\n    try:\n        return \"present\", read_json(path)\n    except ProgressError:",
         ["tests/test_cycle_status_export.py::test_unreadable_status_or_scope_is_row_scoped[cycles]"]),
    Case("M5h #1309 now overflow", "src/kg_microbe_progress/cycle_status.py",
         "    try:\n        now = now.astimezone(timezone.utc)\n    except OverflowError as error:\n        raise ExportInputError(\"export time is outside the representable UTC range\") from error",
         "    now = now.astimezone(timezone.utc)",
         ["tests/test_cycle_status_export.py::test_out_of_range_times_are_input_errors_not_tracebacks"]),
    Case("M6 #1310", "src/kg_microbe_progress/cycle_status.py",
         "def _record_version(ledger: dict[str, Any], record: dict[str, Any]) -> str:\n    \"\"\"A closure record's parent version through kg_microbe_progress._cycle_version.\n\n    The supervisor's record_stage_key prefers the ledger's cycle history over the\n    record's own parent_version; _cycle_version requires them to agree when both\n    exist, so the answer matches whenever the supervisor's is unambiguous.\n    \"\"\"\n    versions = ledger.get(\"cycle_versions\", {})\n    if not isinstance(versions, dict):\n        raise _RowInvalid(\"malformed_ledger\")\n    candidates = []\n    if \"parent_version\" in record:\n        candidates.append(record[\"parent_version\"])\n    if str(record.get(\"cycle\", 1)) in versions:\n        candidates.append(versions[str(record.get(\"cycle\", 1))])\n    if any(not isinstance(value, str) for value in candidates):\n        raise _RowInvalid(\"malformed_ledger\")\n    if any(value not in KNOWN_PARENT_VERSIONS for value in candidates):\n        raise _RowInvalid(\"unsupported_parent_version\")\n    try:\n        return _cycle_version(ledger, record)\n    except ProgressError as error:\n        raise _RowInvalid(\"cycle_version_conflict\") from error\n\n\ndef _record_stage_key(ledger: dict[str, Any], record: dict[str, Any]) -> str | None:\n    \"\"\"Mirror the supervisor's record_stage_key: stage_key, evidence, then cycle version.\"\"\"\n    if record.get(\"stage_key\"):\n        if not isinstance(record[\"stage_key\"], str):\n            raise _RowInvalid(\"malformed_ledger\")\n        return str(record[\"stage_key\"])\n    evidence = record.get(\"goal_evidence_snapshot\")\n    if evidence:\n        try:\n            return evidence_stage_key(evidence)\n        except (WorkflowError, AttributeError, TypeError) as error:\n            raise _RowInvalid(\"malformed_ledger\") from error\n    keys = stage_keys_for_version(_record_version(ledger, record))\n    stage = record.get(\"stage\")\n    return keys[stage - 1] if type(stage) is int and 0 < stage <= len(keys) else None\n\n\n",
         "def _record_version(ledger: dict[str, Any], record: dict[str, Any]) -> str:\n    versions = ledger.get(\"cycle_versions\") or {}\n    version = record.get(\"parent_version\") or versions.get(str(record.get(\"cycle\", 1))) or \"1.0.0\"\n    if version not in KNOWN_PARENT_VERSIONS:\n        raise _RowInvalid(\"unsupported_parent_version\")\n    return str(version)\n\n\ndef _record_stage_key(ledger: dict[str, Any], record: dict[str, Any]) -> str | None:\n    if isinstance(record.get(\"stage_key\"), str):\n        return str(record[\"stage_key\"])\n    keys = stage_keys_for_version(_record_version(ledger, record))\n    stage = record.get(\"stage\")\n    return keys[stage - 1] if type(stage) is int and 0 < stage <= len(keys) else None\n\n\n",
         ["tests/test_cycle_status_export.py::test_record_stage_key_parity_with_supervisor","tests/test_cycle_status_export.py::test_triage_closure_found_through_its_evidence_like_the_supervisor","tests/test_cycle_status_export.py::test_corrupt_ledger_variants_are_row_scoped_state_invalid[record_contradicts_cycle_history]"]),
    Case("M10 #1314", "src/kg_microbe_progress/schema/cycle-status-export.yaml",
         "(?:\\.\\d{6})?\\+00:00$",
         "(?:\\.\\d+)?(?:Z|[+-]\\d{2}:\\d{2})$",
         ["tests/test_cycle_status_export.py::test_timestamps_are_emitted_in_the_one_python39_compatible_form"]),
    Case("M11 #1315 package-data", "pyproject.toml",
         "kg_microbe_progress = [\"schema/*.yaml\"]",
         "kg_microbe_progress = [\"schema/progress.yaml\"]",
         ["tests/test_cycle_status_export.py::test_schema_is_declared_package_data"]),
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
        if text.count(case.fixed) != 1:
            raise SystemExit(f"{case.name}: the fixed hunk is not present exactly once")
        mutated = text.replace(case.fixed, case.reverted)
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
