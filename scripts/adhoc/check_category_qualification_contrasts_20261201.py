"""Save fresh-process synthetic category guard contrasts; issues220/228/267.

Purpose/date: 2026-12-01, distinguish actual endpoint capabilities, context-bound
semantic review, source-instance exclusions and independently recognized reviews.
Inputs: owned source root and Python interpreter. Outputs: exclusive private
mutants, bootstrap/test source, exact commands, streams and results. No scientific
sources, provider calls, native validation, registration, SAVE or admission.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def stamp():
    return datetime.now(timezone.utc).isoformat()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, raw):
    with path.open("xb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    args = parser.parse_args()
    root, output = args.root.resolve(strict=True), args.output.absolute()
    module = root / "src/kg_microbe_governance/artifacts/scripts/authority_category_witness_qualification.py"
    tests = root / "tests/test_authority_category_witness_qualification.py"
    raw, test_raw = module.read_bytes(), tests.read_bytes()
    source = raw.decode()
    output.mkdir(parents=True, exist_ok=False)
    controls = ["test_valid_exact_category_requires_actual_endpoint_and_keeps_no_admission",
                "test_opposing_exact_cells_preserve_support_for_conflict_reducer"]
    cases = [
        ("endpoint-capabilities", 'for purpose in ("identity", "definition"):', 'for purpose in ():',
         ["test_exact_requires_endpoint_identity_and_definition[identity]",
          "test_exact_requires_endpoint_identity_and_definition[definition]",
          "test_exact_requires_endpoint_identity_and_definition[wrong_scope]"]),
        ("semantic-context", 'all(base._canonical(comparison[key]) == base._canonical(value)\n'
         '                     for key, value in facts.items())', 'True',
         ["test_semantic_comparison_binds_actual_contexts_versions_and_scope[category_context_sha256]",
          "test_semantic_comparison_binds_actual_contexts_versions_and_scope[endpoint_context_sha256]",
          "test_semantic_comparison_binds_actual_contexts_versions_and_scope[assertion_scope]",
          "test_semantic_comparison_binds_actual_contexts_versions_and_scope[support]"]),
        ("prefix-copy", 'all(item["sha256"] not in excluded for item in maps)', 'True',
         [f"test_original_source_instance_copies_refuse[{index}-map]" for index in range(4)]),
        ("review-prerequisites", 'base._coverage(item, binding, permitted, prerequisites)',
         'base._coverage(item, binding, permitted, True)',
         [f"test_each_review_is_required_for_exact[{name}]" for name in (
             "source_origin", "independence", "explanation_authorship", "prefix_origin", "prefix_independence")]),
    ]
    summary = {"purpose": "SYNTHETIC_GUARD_CONTRAST_NOT_ADMISSION", "started_at": stamp(),
               "source_sha256": sha(raw), "tests_sha256": sha(test_raw),
               "producer_sha256": sha(Path(__file__).read_bytes()), "cases": []}
    for name, before, after, selectors in cases:
        if source.count(before) != 1:
            raise RuntimeError("Expected one exact mutation site: " + name)
        directory = output / name
        directory.mkdir()
        mutant = directory / "mutant.py"
        test_file = directory / tests.name
        save(mutant, source.replace(before, after).encode())
        save(test_file, test_raw)
        bootstrap = (
            "# Saved bootstrap before fresh-process execution; synthetic source only.\n"
            "import importlib.util\nimport sys\n"
            "from pathlib import Path\n"
            "from kg_microbe_governance.artifacts import scripts\n"
            "name = 'kg_microbe_governance.artifacts.scripts.authority_category_witness_qualification'\n"
            "spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name('mutant.py'))\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "sys.modules[name] = module\nspec.loader.exec_module(module)\n"
            "scripts.authority_category_witness_qualification = module\n")
        save(directory / "conftest.py", bootstrap.encode())
        argv = [str(args.python), "-B", "-m", "pytest", "-q", "--confcutdir=" + str(directory),
                "-o", "pythonpath=" + str(root / "src"), "-o", "cache_dir=" + str(directory / "cache"),
                "--basetemp=" + str(directory / "fixtures"),
                *[str(test_file) + "::" + item for item in selectors + controls]]
        intent = {"command": argv, "cwd": str(root), "mutant_sha256": sha(mutant.read_bytes()),
                  "test_sha256": sha(test_raw), "bootstrap_sha256": sha(bootstrap.encode()),
                  "expected_failures": len(selectors), "expected_controls": len(controls), "started_at": stamp()}
        save(directory / "INTENT.json", (json.dumps(intent, indent=2) + "\n").encode())
        env = {**os.environ, "PYTHONPATH": str(root / "src"), "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONNOUSERSITE": "1", "PYTHONPYCACHEPREFIX": str(directory / "bytecode")}
        with (directory / "stdout").open("xb") as stdout, (directory / "stderr").open("xb") as stderr:
            child = subprocess.Popen(argv, cwd=root, env=env, stdout=stdout, stderr=stderr, start_new_session=True)
            timed_out = False
            try:
                code = child.wait(timeout=120)
            except subprocess.TimeoutExpired:
                timed_out = True
                os.killpg(child.pid, signal.SIGKILL)
                code = child.wait()
        text = (directory / "stdout").read_text()
        result = {**intent, "finished_at": stamp(), "exit_code": code, "timed_out": timed_out,
                  "stdout_sha256": sha((directory / "stdout").read_bytes()),
                  "stderr_sha256": sha((directory / "stderr").read_bytes()),
                  "did_not_raise_count": text.count("DID NOT RAISE"),
                  "expected_summary_observed": f"{len(selectors)} failed, {len(controls)} passed" in text}
        save(directory / "RESULT.json", (json.dumps(result, indent=2) + "\n").encode())
        summary["cases"].append(result)
        if code != 1 or timed_out or not result["expected_summary_observed"] or result["did_not_raise_count"] != len(selectors):
            save(output / "PARTIAL.json", (json.dumps(summary, indent=2) + "\n").encode())
            raise RuntimeError("Contrast did not demonstrate the intended guard: " + name)
    if module.read_bytes() != raw or tests.read_bytes() != test_raw:
        raise RuntimeError("Final source/test bytes changed")
    summary["finished_at"] = stamp()
    summary["source_unchanged"] = True
    save(output / "RESULT.json", (json.dumps(summary, indent=2) + "\n").encode())
    print(json.dumps({"result": str(output / "RESULT.json"), "sha256": sha((output / "RESULT.json").read_bytes())}))


if __name__ == "__main__":
    main()
