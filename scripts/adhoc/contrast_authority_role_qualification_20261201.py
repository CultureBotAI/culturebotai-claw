#!/usr/bin/env python3
"""2026-12-01, issues220/228/267: fresh-process role-qualification contrasts.

Inputs: owned source root and independently expected final module/test digests.
Outputs: exclusive private source/test/plugin copies, two mutants, native pytest
streams and receipts. No in-place mutation, actual-source replay, native proof,
scientific data, acquisition or installed-runtime changes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def pin(path, expected=None):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected regular retained source")
    raw = path.read_bytes()
    result = {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    if expected is not None and result["sha256"] != expected:
        raise ValueError("Frozen contrast input differs")
    return result


def save(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(raw, bytes):
        raw = (json.dumps(raw, indent=2, sort_keys=True) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    if path.read_bytes() != raw:
        raise ValueError("Contrast evidence differs")
    return pin(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--expect-module", required=True)
    parser.add_argument("--expect-tests", required=True)
    parser.add_argument("--leaf", required=True)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    if root != args.root or "/" in args.leaf or args.leaf in {"", ".", ".."}:
        raise ValueError("Exact owned root and new leaf required")
    module = root / "src/kg_microbe_governance/artifacts/scripts/authority_role_witness_qualification.py"
    tests = root / "tests/test_authority_role_witness_qualification.py"
    inputs = [pin(module, args.expect_module), pin(tests, args.expect_tests)]
    source = module.read_text()
    test_raw = tests.read_bytes()
    out = root / "scripts/adhoc/.temp/authority-role-qualification-contrast" / args.leaf
    out.mkdir(parents=True)
    originals = [save(out / "original/module.py", source.encode()), save(out / "original/test_role.py", test_raw)]
    scenarios = [
        ("bridge-copy", 'base.require(bridge["sha256"] not in excluded,', 'base.require(True,',
         "original_source_copy_refuses_for_both_authorities or valid_role_binding_preserves_original", 4, 5),
        ("bridge-review", 'for key in REVIEW_FIELDS])', 'for key in REVIEW_FIELDS if key != "bridge_independence"])',
         "exact_coverage_requires_each_independent_review or valid_role_binding_preserves_original", 1, 5),
    ]
    results = []
    for name, old, replacement, expression, failures, passes in scenarios:
        if source.count(old) != 1:
            raise ValueError("Exact contrast guard differs: " + name)
        case = out / name
        case.mkdir()
        mutated = save(case / "mutant.py", source.replace(old, replacement).encode())
        copied_test = save(case / "test_role.py", test_raw)
        plugin = '''import importlib.util
import sys
from pathlib import Path
from kg_microbe_governance.artifacts import scripts
name = "kg_microbe_governance.artifacts.scripts.authority_role_witness_qualification"
spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("mutant.py"))
module = importlib.util.module_from_spec(spec)
sys.modules[name] = module
spec.loader.exec_module(module)
setattr(scripts, "authority_role_witness_qualification", module)
'''
        plugin_pin = save(case / "conftest.py", plugin.encode())
        command = [sys.executable, "-B", "-m", "pytest", "-q", "--tb=short", str(case / "test_role.py"),
                   "--confcutdir", str(case), "-k", expression, "--basetemp", str(case / "fixtures"),
                   "-o", "cache_dir=" + str(case / "cache")]
        env = os.environ.copy()
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONPYCACHEPREFIX=str(case / "pycache"),
                   PYTHONPATH=os.pathsep.join([str(root / "src"), str(root)]), UV_OFFLINE="1",
                   UV_PYTHON_DOWNLOADS="never")
        started = datetime.now(timezone.utc).isoformat()
        with (case / "stdout").open("xb") as stdout, (case / "stderr").open("xb") as stderr:
            process = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                     stdout=stdout, stderr=stderr, timeout=120, check=False)
        text = (case / "stdout").read_text()
        expected = f"{failures} failed, {passes} passed"
        meaningful = process.returncode == 1 and expected in text and text.count("DID NOT RAISE") == failures
        receipt = save(case / "receipt.json", {
            "started_at_utc": started, "finished_at_utc": datetime.now(timezone.utc).isoformat(),
            "command": command, "cwd": str(root), "actual_exit": process.returncode,
            "mutant": mutated, "test": copied_test, "plugin": plugin_pin,
            "stdout": pin(case / "stdout"), "stderr": pin(case / "stderr"),
            "expected_failure_count": failures, "expected_control_pass_count": passes,
            "meaningful_expected_failures": meaningful,
        })
        results.append(receipt)
        if not meaningful:
            raise ValueError("Contrast did not establish intended guard distinction: " + name)
    for path, expected in [(module, args.expect_module), (tests, args.expect_tests)]:
        pin(path, expected)
    result = save(out / "RESULT.json", {"status": "EXPECTED_GUARD_FAILURES_AND_POSITIVE_CONTROLS",
        "observed_at_utc": datetime.now(timezone.utc).isoformat(), "inputs": inputs,
        "preserved_originals": originals, "contrasts": results, "frozen_source_unchanged": True,
        "native_admission": False, "scientific_approval": False})
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
