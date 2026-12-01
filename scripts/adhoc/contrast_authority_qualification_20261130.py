#!/usr/bin/env python3
"""Prepare one private guard-removal contrast; issues220/228/267, 2026-11-30.

Inputs: final local source/tests and explicit new output leaf. Outputs: exact
beforeimages, one prerequisite-guard mutant, a derived synthetic test module and
hash manifest. Does not run tests or read any scientific source/registration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = args.output.absolute()
    if not output.is_relative_to(root / "scripts/adhoc/.temp"):
        raise ValueError("Private contrast must remain under owned scripts/adhoc/.temp")
    module = root / "src/kg_microbe_governance/artifacts/scripts/authority_witness_qualification.py"
    tests = root / "tests/test_authority_witness_qualification.py"
    source, test_source = module.read_bytes(), tests.read_bytes()
    guard = ('        require(prerequisites, "Qualified coverage requires independent origin, '
             'independence and authorship")')
    if source.decode().count(guard) != 1:
        raise ValueError("Exact prerequisite guard must appear once")
    mutant = source.decode().replace(guard, "        # MUTANT: independently reviewed prerequisites omitted")
    old_import = ("from kg_microbe_governance.artifacts.scripts import "
                  "authority_witness_qualification as contract")
    if test_source.decode().count(old_import) != 1:
        raise ValueError("Expected one source import")
    output.mkdir(parents=True)
    replacement = (
        "import importlib.util\n"
        "from pathlib import Path\n"
        "_spec = importlib.util.spec_from_file_location("
        "'authority_qualification_mutant', Path(__file__).with_name('mutant.py'))\n"
        "contract = importlib.util.module_from_spec(_spec)\n"
        "_spec.loader.exec_module(contract)"
    )
    files = {"source.before.py": source, "tests.before.py": test_source,
             "mutant.py": mutant.encode(),
             "test_mutant.py": test_source.decode().replace(old_import, replacement).encode()}
    pins = {}
    for name, raw in files.items():
        with (output / name).open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        pins[name] = {"bytes": len(raw), "sha256": digest(raw)}
    if module.read_bytes() != source or tests.read_bytes() != test_source:
        raise ValueError("Source changed while preparing contrast")
    manifest = {"purpose": "Fresh-process guard contrast; no scientific execution",
                "date": "2026-11-30", "files": pins,
                "expected": "3 prerequisite refusals fail; 4 valid role controls pass",
                "pytest_selection": "qualified_requires_independent_reviews or valid_exact_role",
                "source_unchanged": True, "producer_sha256": digest(Path(__file__).read_bytes())}
    with (output / "manifest.json").open("x") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    print(json.dumps(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
