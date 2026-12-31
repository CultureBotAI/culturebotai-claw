"""Mutation receipts for the final-review fixes on PR #1302 (round 3), 2026-11-30.

Purpose: show that each fix of this round is held by a test that fails without
it. Issues: #1328 (an older status.json tick is kept when it agrees with the
ledger, and #1320's property is kept: an older tick that disagrees cannot hold
the row), #1329 (the four fail-closed mutants and five field mutants named in
the final review of 87736d4, plus the STOP contrast), #1330 (a '..' runtime
gets an accurate message) and #1323 (RecursionError from deeply nested JSON is
row-scoped or an input error, never a traceback). #1331 and #1332 change only
documentation and the mutation scripts, so they have no mutant.

Method: the checkout this script lives in is copied to a disposable temporary
directory, so tracked files are never rewritten; a killed run leaves only that
directory behind. In the copy, the whole test file must pass first. For each
case the named tests must pass, the listed hunks are reverted, the named tests
must fail with pytest exit code 1 (a test failure, never a collection or usage
error), and the original bytes are restored and checked by SHA-256. The whole
test file must pass again at the end.

Inputs: the working tree of this checkout, committed or not, read only.
Outputs: JSON receipts at --output (keep them under the ignored .temp/) and a
one-line JSON summary on stdout; exit 0 only when every check above holds. No
Git, network or GitHub operation is performed. Run from the checkout root:
  uv run --frozen --extra dev python scripts/adhoc/check_cycle_status_export_mutations_1328.py \
    --output .temp/cycle-status-mutations-1328.json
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
READER = "src/kg_microbe_progress/__init__.py"
TEST_FILE = "tests/test_cycle_status_export.py"
TESTS = TEST_FILE + "::"
DISAGREE = TESTS + "test_older_tick_is_dropped_only_when_it_disagrees_with_the_ledger"
# Not copied: VCS metadata, the virtualenv (the running interpreter is used),
# ignored session state and caches.
IGNORED = (".git", ".venv", ".temp", "workspace", "__pycache__", ".mypy_cache",
           ".pytest_cache", ".ruff_cache", "node_modules")
AGREEMENT = ('    tick = (status.get("cycle"), status.get("stage"), status.get("phase"), '
             'decision.get("reason"))\n'
             '    saved = (cycle, stage, ledger.get("phase"), ledger.get("blocked_reason"))\n')


class Case(NamedTuple):
    name: str
    path: str
    hunks: list[tuple[str, str]]  # (fixed, reverted), each fixed text present exactly once
    selectors: list[str]


def compared(*fields: int) -> str:
    """The agreement tuples restricted to the given positions (cycle, stage, phase, reason)."""
    tick = ('status.get("cycle")', 'status.get("stage")', 'status.get("phase")', 'decision.get("reason")')
    saved = ("cycle", "stage", 'ledger.get("phase")', 'ledger.get("blocked_reason")')
    keep = [index for index in range(4) if index in fields]
    return (f"    tick = ({', '.join(tick[index] for index in keep)},)\n"
            f"    saved = ({', '.join(saved[index] for index in keep)},)\n")


CASES = [
    # #1328 and #1320
    Case("R1 #1328 every older tick dropped (87736d4)", SOURCE, [(
        "    if updated <= observed and not _tick_agrees(status, ledger, cycle, stage):\n",
        "    if updated <= observed:\n")],
        [TESTS + "test_mid_sweep_ledger_save_keeps_state_revision_and_blocker", DISAGREE + "[agrees]"]),
    Case("R2 #1328 cycle not compared", SOURCE, [(AGREEMENT, compared(1, 2, 3))],
         [DISAGREE + "[cycle]"]),
    Case("R3 #1328 stage not compared", SOURCE, [(AGREEMENT, compared(0, 2, 3))],
         [DISAGREE + "[stage]"]),
    Case("R4 #1328 phase not compared", SOURCE, [(AGREEMENT, compared(0, 1, 3))],
         [DISAGREE + "[phase]"]),
    Case("R5 #1328 reason not compared", SOURCE, [(AGREEMENT, compared(0, 1, 2))],
         [DISAGREE + "[reason]"]),
    Case("R6 #1328 type-loose comparison", SOURCE, [(
        "    return all(type(left) is type(right) and left == right for left, right in zip(tick, saved))\n",
        "    return all(left == right for left, right in zip(tick, saved))\n")],
        [DISAGREE + "[cycle_is_bool]"]),
    Case("R7 #1328 no guard for a tick without a decision", SOURCE, [(
        "    decision = status.get(\"decision\")\n    if not isinstance(decision, dict):\n"
        "        return False\n    tick = (",
        "    decision = status.get(\"decision\")\n    tick = (")],
        [DISAGREE + "[no_decision]"]),
    Case("R8 #1320 agreement on the goal alone (e55c994)", SOURCE, [(AGREEMENT, compared(0, 1))],
         [TESTS + "test_latest_tick_is_tied_to_the_ledger_goal", DISAGREE + "[phase]",
          DISAGREE + "[reason]"]),
    # #1329: the four fail-closed mutants, the STOP contrast and the five field mutants
    Case("F1 #1329 missing heartbeat treated as current", SOURCE, [(
        '    observation = "missing"\n', '    observation = "current"\n')],
        [TESTS + "test_missing_heartbeat_makes_local_cleanup_unverifiable"]),
    Case("F2 #1329 invalid durability reported verified", SOURCE, [(
        "    except (ValueError, TypeError, AttributeError):\n"
        "        entry[\"reason\"] = \"durability_invalid\"\n        return entry\n",
        "    except (ValueError, TypeError, AttributeError):\n"
        "        entry[\"status\"] = \"verified\"\n        return entry\n")],
        [TESTS + "test_invalid_durability_observation_is_unknown_never_verified"]),
    Case("F3 #1329 STOP branch removed from host_unobserved", SOURCE, [(
        '        return self.observation != "current" or (self.stop_requested and self.running is False)\n',
        '        return self.observation != "current"\n')],
        [TESTS + "test_stop_with_the_supervisor_not_running_makes_local_cleanup_unverifiable"]),
    Case("F3b #1329 STOP alone makes the host unobserved", SOURCE, [(
        '        return self.observation != "current" or (self.stop_requested and self.running is False)\n',
        '        return self.observation != "current" or self.stop_requested\n')],
        [TESTS + "test_stop_with_the_supervisor_not_running_makes_local_cleanup_unverifiable"]),
    Case("F4 #1329 verified regardless of predecessor", SOURCE, [(
        "        verified = outcome is not None\n", "        verified = True\n")],
        [TESTS + "test_target_without_a_verified_closure_has_only_pending_obligations"]),
    Case("P1 #1329 pending_next_profile reads workflow_profile_path", SOURCE, [(
        '"pending_next_profile": bool(target.get("workflow_next_profile_path")),',
        '"pending_next_profile": bool(target.get("workflow_profile_path")),')],
        [TESTS + "test_pinning_revision_and_awaiting_goal_fields_follow_their_inputs"]),
    Case("P2 #1329 is_current_parent forced true", SOURCE, [(
        '"is_current_parent": version == MAINTENANCE_PARENT_VERSION,',
        '"is_current_parent": True,')],
        [TESTS + "test_pinning_revision_and_awaiting_goal_fields_follow_their_inputs"]),
    Case("P3 #1329 repository_baseline_head forced null", SOURCE, [(
        '"repository_baseline_head": _sha40(ledger.get("baseline_head")),',
        '"repository_baseline_head": None,')],
        [TESTS + "test_pinning_revision_and_awaiting_goal_fields_follow_their_inputs"]),
    Case("P4 #1329 freshness_fetched_head forced null", SOURCE, [(
        '"freshness_fetched_head": _sha40(pre_goal.get("after"))\n'
        '            if isinstance(pre_goal, dict) else None,',
        '"freshness_fetched_head": None,')],
        [TESTS + "test_pinning_revision_and_awaiting_goal_fields_follow_their_inputs"]),
    Case("P5 #1329 awaiting_goal forced false", SOURCE, [(
        '"awaiting_goal": ledger.get("awaiting_goal") is True,', '"awaiting_goal": False,')],
        [TESTS + "test_pinning_revision_and_awaiting_goal_fields_follow_their_inputs"]),
    # #1330
    Case("D1 #1330 '..' blamed on a symlink", SOURCE, [(
        '    if ".." in root.parts:\n'
        "        # resolve() drops the component, so the alias comparison below could\n"
        "        # never match and would blame a symlink that need not exist (#1330).\n"
        "        raise ExportInputError(\"runtime must be named without '..' components; "
        "pass its canonical path\")\n", "")],
        [TESTS + "test_runtime_with_a_dotdot_component_is_refused_with_an_accurate_message"]),
    # #1323
    Case("X1 #1323 read_json lets RecursionError escape", READER, [(
        "    except (OSError, ValueError, RecursionError) as exc:\n",
        "    except (OSError, ValueError) as exc:\n")],
        [TESTS + "test_deeply_nested_runtime_json_is_an_error_not_a_traceback"]),
    Case("X2 #1323 row scope lets RecursionError escape", SOURCE, [(
        "    except (TypeError, AttributeError, KeyError, ValueError, OSError, RecursionError):\n",
        "    except (TypeError, AttributeError, KeyError, ValueError, OSError):\n")],
        [TESTS + "test_json_too_deep_to_process_is_row_scoped"]),
]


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


def fingerprint() -> dict[str, str]:
    """SHA-256 of every file a case edits, in the checkout itself (never written)."""
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in sorted({case.path for case in CASES})}


def run(tree: Path) -> dict[str, object]:
    env = environment(tree)
    check_imports(tree, env)
    baseline = pytest(tree, env, [TEST_FILE])
    receipts = []
    for case in CASES:
        path = tree / case.path
        original = path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        text = original.decode()
        mutated = text
        for fixed, reverted in case.hunks:
            if text.count(fixed) != 1:
                raise SystemExit(f"{case.name}: a fixed hunk is not present exactly once")
            mutated = mutated.replace(fixed, reverted)
        green = pytest(tree, env, case.selectors)
        try:
            path.write_bytes(mutated.encode())
            red = pytest(tree, env, case.selectors)
        finally:
            path.write_bytes(original)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"{case.name}: source bytes were not restored in the copy")
        receipts.append({"case": case.name, "file": case.path, "selectors": case.selectors,
                         "green_before": [green.returncode, summary(green)],
                         "red_reverted": [red.returncode, summary(red)]})
    final = pytest(tree, env, [TEST_FILE])
    return {"baseline": [baseline.returncode, summary(baseline)], "cases": receipts,
            "final": [final.returncode, summary(final)]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    before = fingerprint()
    with tempfile.TemporaryDirectory(prefix="cycle-status-mutations-") as scratch:
        tree = Path(scratch) / "tree"
        shutil.copytree(ROOT, tree, symlinks=True, ignore=shutil.ignore_patterns(*IGNORED))
        result = run(tree)
    if fingerprint() != before:
        raise SystemExit("the checkout's sources changed during the run")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    cases = result["cases"]
    assert isinstance(cases, list)
    failures = [item["case"] for item in cases
                if item["green_before"][0] != 0 or item["red_reverted"][0] != 1]
    killed = sum(1 for item in cases if item["red_reverted"][0] == 1)
    print(json.dumps({"baseline": result["baseline"], "cases": len(cases), "killed": killed,
                      "failures": failures, "final": result["final"]}))
    healthy = result["baseline"][0] == 0 and result["final"][0] == 0  # type: ignore[index]
    return 0 if healthy and not failures else 1


if __name__ == "__main__":
    sys.exit(main())
