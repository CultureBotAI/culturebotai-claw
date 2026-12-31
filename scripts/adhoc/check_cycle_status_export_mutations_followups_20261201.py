"""Mutation receipts for the cycle-status-export follow-ups of PR #1302, 2026-12-01.

Purpose: show that each fix for #1324, #1325, #1326, #1333, #1334, #1335 and
#1336 is held by a test that fails without it. #1336 changes only tests: its
case reverts the status fixture to the shape that Python 3.14 decodes, and the
depth-3 case reproduces 3.14's identity_mismatch on any interpreter. The 3.11
half of #1336 (pinning a 2000-level workflow with json.dumps) cannot be
reverted on another interpreter; run tests/test_cycle_status_export.py under
Python 3.11 for that receipt. After the PR's review (#1339-#1345), C1 is split
into C1a-C1c (#1340) and H1 holds the re-pinned real-depth workflow (#1339).
After the re-review, C1d checks the cap only after the loop (#1350). H1 is
killed only where the decoder accepts depth 2000 (observed on Python 3.12 and
3.13; 3.14 not run, #1356); on
3.11 read_json refuses it first, and the injected
test_json_too_deep_to_process_is_row_scoped holds the catch instead (#1352).

Method (the harness of check_cycle_status_export_mutations_1328.py): the
checkout this script lives in is copied to a disposable temporary directory,
so tracked files are never rewritten. In the copy, the whole test file must
pass first. For each case the named tests must pass, the listed hunks are
reverted, the named tests must fail with pytest exit code 1 (a test failure,
never a collection or usage error), and the original bytes are restored and
checked by SHA-256. The whole test file must pass again at the end.

Inputs: the working tree of this checkout, committed or not, read only.
Outputs: JSON receipts at --output (keep them under the ignored .temp/) and a
one-line JSON summary on stdout; exit 0 only when every check above holds. No
Git, network or GitHub operation is performed. Issues #1324-#1326, #1333-#1336;
branch fix/cycle-status-export-followups-20261201T0435Z. Run from the checkout root:
  uv run --frozen --extra dev python scripts/adhoc/check_cycle_status_export_mutations_followups_20261201.py \
    --output .temp/cycle-status-mutations-followups.json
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
IGNORED = (".git", ".venv", ".temp", "workspace", "__pycache__", ".mypy_cache",
           ".pytest_cache", ".ruff_cache", "node_modules")

FIXED_HASH = '''    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        if info.st_size > MAX_MANIFEST_BYTES:
            raise OSError("file exceeds the manifest size limit")
        hasher = hashlib.sha256()
        total = 0
        while chunk := os.read(descriptor, HASH_CHUNK_BYTES):
            total += len(chunk)
            if total > MAX_MANIFEST_BYTES:  # the file grew after fstat
                raise OSError("file exceeds the manifest size limit")
            hasher.update(chunk)
        return hasher.hexdigest()
    finally:
        os.close(descriptor)
'''
# c4f4bca's implementation: fdopen owns the descriptor only once it accepts it.
ORIGINAL_HASH = '''    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("not a regular file")
        return hashlib.sha256(stream.read()).hexdigest()
'''
NESTED_STATUS = '''    (root / key / "status.json").write_text(
        '{"run_id": "%s", "repository_key": "%s", "updated_at": %s"%s"%s}'
        % (root.name, key, "[" * depth, TICK, "]" * depth))
'''
# c4f4bca's fixture: no identity, the nesting beside a valid updated_at.
ORIGINAL_STATUS = '''    (root / key / "status.json").write_text(
        '{"updated_at": "%s", "nested": %s%s}' % (TICK, "[" * depth, "]" * depth))
'''
BUSY_FIXED = '''    if reason in AGENT_BUSY_REASONS:
        # The whole reason, never a substring: "busy" also occurs in lock-busy
        # and in an agent's free-form summary.
        return "agent_busy"
    for needle, code in (
'''
BUSY_ORIGINAL = '''    for needle, code in (
        ("busy/background/queued", "agent_busy"),
        ("native execution busy", "agent_busy"),
'''
REASON_GATE = '''    if decision.get("blocker") is None:
        # Not a blocker tick: its own reason stands in for the ledger's (#1335).
        saved = saved[:3] + (decision.get("reason"),)
'''
DISAGREE = TESTS + "test_older_tick_is_dropped_only_when_it_disagrees_with_the_ledger"
SEPARATELY = TESTS + "test_runtimes_pinning_different_manifests_are_told_to_export_separately"
HOME = TESTS + "test_home_relative_manifest_pin_is_expanded_like_the_fleet_loader"
CAPPED = TESTS + "test_manifest_hash_is_chunked_and_capped"
CLOSED = TESTS + "test_manifest_hash_closes_the_descriptor_of_a_directory"
BUSY = TESTS + "test_agent_busy_derives_from_the_supervisor_decision"
REVISION = TESTS + "test_changed_reason_without_a_blocker_keeps_one_revision"
NESTED = TESTS + "test_nested_status_is_unreadable_whether_or_not_the_decoder_accepts_its_depth"


class Case(NamedTuple):
    name: str
    path: str
    hunks: list[tuple[str, str]]  # (fixed, reverted), each fixed text present exactly once
    selectors: list[str]


CASES = [
    Case("A1 #1324 different pins get the --manifest advice", SOURCE, [(
        "    if len(pins) > 1:\n"
        "        # No single --manifest has the bytes of two different pins (#1324).\n"
        '        raise ExportInputError("runtimes pin fleet manifests with different bytes; export them "\n'
        '                               "separately, each with its pinned file as --manifest")\n', "")],
        [SEPARATELY]),
    Case("B1 #1325 '~' not expanded", SOURCE, [(
        "                pin = str(Path(pin).expanduser())\n", "                pass\n")],
        [HOME]),
    Case("B2 #1325 unknown home escapes as RuntimeError", SOURCE, [(
        "        except (OSError, ValueError, RuntimeError) as error:\n"
        '            raise ExportInputError("a runtime config pins a fleet manifest that cannot be read")',
        "        except (OSError, ValueError) as error:\n"
        '            raise ExportInputError("a runtime config pins a fleet manifest that cannot be read")')],
        [HOME]),
    # Split after review finding R2 (#1340): each cap check and the chunking alone.
    Case("C1a #1326 no fstat size cap", SOURCE, [
        ("        if info.st_size > MAX_MANIFEST_BYTES:\n"
         '            raise OSError("file exceeds the manifest size limit")\n', "")],
        [CAPPED]),
    Case("C1b #1326/#1340 no read-loop size cap (file grown after fstat)", SOURCE, [
        ("            if total > MAX_MANIFEST_BYTES:  # the file grew after fstat\n"
         '                raise OSError("file exceeds the manifest size limit")\n', "")],
        [CAPPED]),
    Case("C1d #1350 cap checked only after the read loop", SOURCE, [
        ("            if total > MAX_MANIFEST_BYTES:  # the file grew after fstat\n"
         '                raise OSError("file exceeds the manifest size limit")\n'
         "            hasher.update(chunk)\n"
         "        return hasher.hexdigest()\n",
         "            hasher.update(chunk)\n"
         "        if total > MAX_MANIFEST_BYTES:\n"
         '            raise OSError("file exceeds the manifest size limit")\n'
         "        return hasher.hexdigest()\n")],
        [CAPPED]),
    Case("C1c #1326/#1340 whole file in one read", SOURCE, [
        ("        while chunk := os.read(descriptor, HASH_CHUNK_BYTES):\n",
         "        while chunk := os.read(descriptor, MAX_MANIFEST_BYTES + 1):\n")],
        [CAPPED]),
    Case("D1 #1334 c4f4bca descriptor handling", SOURCE, [(FIXED_HASH, ORIGINAL_HASH)], [CLOSED]),
    Case("E1 #1333 c4f4bca busy needles", READER, [(BUSY_FIXED, BUSY_ORIGINAL)], [BUSY]),
    Case("E2 #1333 busy reasons matched as substrings", READER, [(
        "    if reason in AGENT_BUSY_REASONS:\n",
        "    if any(text in reason for text in AGENT_BUSY_REASONS):\n")], [BUSY]),
    Case("F1 #1335 reason compared for every tick", SOURCE, [(REASON_GATE, "")], [REVISION]),
    Case("F2 #1335 reason compared for no tick", SOURCE, [(
        '    if decision.get("blocker") is None:\n', "    if True:\n")],
        [DISAGREE + "[reason]"]),
    Case("G1 #1336 c4f4bca status fixture (3.14 decodes it: identity_mismatch)", TEST_FILE,
         [(NESTED_STATUS, ORIGINAL_STATUS)], [NESTED + "[3]"]),
    # Review finding R1 (#1339): the re-pinned real-depth workflow reaches the deep
    # digest or copy, so the row scope's RecursionError catch is held by it too.
    Case("H1 #1339 row scope lets RecursionError escape (real depth)", SOURCE, [(
        "    except (TypeError, AttributeError, KeyError, ValueError, OSError, RecursionError):\n",
        "    except (TypeError, AttributeError, KeyError, ValueError, OSError):\n")],
        [TESTS + "test_real_deeply_nested_workflow_is_row_scoped_on_every_python"]),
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
