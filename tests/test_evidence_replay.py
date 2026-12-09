"""Offline contrasts for replaying the quote gate through the validator's matcher.

Every fixture is synthetic. The matcher is injected, so no test installs or
fetches anything; the worker tests run the validator the dev extra installs.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from kg_microbe_evidence import EvidenceConfig, EvidenceError, replay
from kg_microbe_evidence.replay import MatchRun, Pair

ABSTRACT = "Alpha binds beta in synthetic cells. The reactivation of gamma was rapid."
CACHE = (f"# PMID:1\n\n**Title:** A synthetic title.\n\n## Abstract\n\n{ABSTRACT}\n\n"
         "## Curator notes\nAn invented note that is not source text.\n")
# Gate verdict, then what the injected matcher answers for the raw quote.
ITEMS = [
    ({"reference": "PMID:1", "snippet": "Alpha  binds\nbeta"}, "OK", (True, "match")),
    ({"reference": "PMID:1", "snippet": "activation of gamma"}, "OK", (False, "inside_longer_word")),
    ({"reference": "PMID:1", "snippet": "Alpha binds [the] beta"}, "SNIPPET_NOT_IN_SOURCE", (True, "match")),
    ({"reference": "PMID:1", "snippet": "Delta was absent"}, "SNIPPET_NOT_IN_SOURCE", (False, "part_not_found")),
    ({"reference": "PMID:2", "snippet": "Alpha binds beta"}, "MISSING_CACHE", None),
    ({"reference": "PMID:1"}, "NO_QUOTE", None),
]
CONFIG = EvidenceConfig("references_cache", reference_fields=("reference",), snippet_fields=("snippet",))
LEDGER = "record\treference\tverdict\tquote_sha256\tissue\n"


def mech(root: Path, items: list[dict], record: str = "data/r.yaml") -> Path:
    (root / "references_cache").mkdir(parents=True)
    (root / "references_cache/PMID_1.md").write_text(CACHE)
    (root / record).parent.mkdir(parents=True)
    (root / record).write_text(yaml.safe_dump({"id": "R1", "evidence": items}))
    return root


class FakeMatcher:
    """Answers by raw quote and keeps what it was handed."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, pairs):
        self.calls.append(list(pairs))
        return MatchRun({"validator": replay.VALIDATOR, "version": "fake"},
                        {pair.id: self.answers[pair.quote] for pair in pairs})


@pytest.fixture
def fixture(tmp_path):
    root = mech(tmp_path / "mech", [item for item, _, _ in ITEMS])
    answers = {item["snippet"]: answer for item, _, answer in ITEMS if answer}
    return root, FakeMatcher(answers)


def test_gate_verdicts_are_the_gates_own(fixture):
    root, _ = fixture
    report, _, _ = replay.collect(root, ["data/*.yaml"], CONFIG)
    assert [row["verdict"] for row in report["results"]] == [verdict for _, verdict, _ in ITEMS]


def test_tables_count_each_direction_of_disagreement(fixture):
    root, matcher = fixture
    summary = replay.replay(*replay.collect(root, ["data/*.yaml"], CONFIG), matcher)
    assert summary["gate_ok"] == {"items": 2, "match": 1, "no_match": 1,
                                  "no_match_reasons": {"inside_longer_word": 1}}
    assert summary["gate_failing"] == {
        "SNIPPET_NOT_IN_SOURCE": {"items": 2, "match": 1, "no_match": 1,
                                  "no_match_reasons": {"part_not_found": 1}},
        "not_compared_no_source_text": {"MISSING_CACHE": 1},
    }
    assert [row["replay"] for row in summary["rows"]] == [
        "match", "no_match", "match", "no_match", "not_compared", "not_compared"]
    assert [row["quote_bearing"] for row in summary["rows"]] == ["yes"] * 5 + ["no"]


def test_matcher_gets_the_raw_quote_and_only_the_abstract_body(fixture):
    root, matcher = fixture
    replay.replay(*replay.collect(root, ["data/*.yaml"], CONFIG), matcher)
    (pairs,) = matcher.calls
    assert [pair.id for pair in pairs] == [0, 1, 2, 3]
    assert pairs[0].quote == "Alpha  binds\nbeta"  # not normalized on claw's side
    assert {pair.source for pair in pairs} == {ABSTRACT}
    assert {pair.reference for pair in pairs} == {"PMID:1"}


@pytest.mark.parametrize(("row", "field", "value", "message"), [
    (0, "quote_sha256", "0" * 64, "quote does not hash"),
    (0, "cache_sha256", "0" * 64, "cache does not hash"),
    (0, "verdict", "SNIPPET_NOT_IN_SOURCE", "does not reproduce the gate verdict"),
    (2, "verdict", "OK", "does not reproduce the gate verdict"),
    (0, "location", "$.evidence[9]", "changed after the gate read it"),
])
def test_a_pair_that_differs_from_the_gate_row_is_refused(fixture, monkeypatch, row, field, value, message):
    root, _ = fixture
    real = replay.validate_corpus

    def drifted(*args, **kwargs):
        report = real(*args, **kwargs)
        report["results"][row][field] = value
        return report

    monkeypatch.setattr(replay, "validate_corpus", drifted)
    with pytest.raises(EvidenceError, match=message):
        replay.collect(root, ["data/*.yaml"], CONFIG)


def test_an_unanswered_item_is_refused_not_dropped(fixture):
    root, _ = fixture

    def partial(pairs):
        return MatchRun({}, {pair.id: (True, "match") for pair in pairs[1:]})

    with pytest.raises(EvidenceError, match="every compared item"):
        replay.replay(*replay.collect(root, ["data/*.yaml"], CONFIG), partial)


def test_nothing_comparable_reports_zero_without_calling_the_matcher(tmp_path):
    root = mech(tmp_path / "mech", [{"reference": "PMID:2", "snippet": "Alpha binds beta"}])

    def never(pairs):
        raise AssertionError("no comparable item, so no matcher call")

    summary = replay.replay(*replay.collect(root, ["data/*.yaml"], CONFIG), never)
    assert summary["gate_ok"]["items"] == summary["gate_ok"]["match"] == summary["gate_ok"]["no_match"] == 0
    assert summary["gate_failing"]["not_compared_no_source_text"] == {"MISSING_CACHE": 1}
    rendered = replay.render({"mech": "m", "repository": "o/r", "revision": "0" * 40, **summary})
    assert rendered["tsv"].splitlines()[0].split("\t") == list(replay.TSV_COLUMNS)
    assert "not run" in rendered["md"]


def test_worker_runs_isolated_with_the_requested_validator():
    command = replay.worker_command("0.10.0")
    assert command[:4] == ["uv", "run", "--isolated", "--no-project"]
    assert command[command.index("--with") + 1] == "linkml-reference-validator==0.10.0"
    assert command[-4:] == ["python", "-I", str(replay.WORKER), "0.10.0"]
    assert "--python" not in command
    assert replay.worker_command("0.10.0", "3.13")[6:8] == ["--python", "3.13"]


@pytest.mark.parametrize(("text", "message"), [
    ('{"validator": "linkml-reference-validator", "version": "0.2.1"}\n', "did not report"),
    ('{"validator": "linkml-reference-validator", "version": "0.10.0"}\n'
     '{"id": 0, "found": true, "reason": "match"}\n{"id": 0, "found": true, "reason": "match"}\n',
     "malformed or repeated"),
    ('{"validator": "linkml-reference-validator", "version": "0.10.0"}\n'
     '{"id": 0, "found": "yes", "reason": "match"}\n', "malformed or repeated"),
    ('{"validator": "linkml-reference-validator", "version": "0.10.0"}\n', "every pair"),
])
def test_worker_output_must_answer_each_pair_once(text, message):
    with pytest.raises(EvidenceError, match=message):
        replay.parse_worker_output(text, [Pair(0, "PMID:1", "q", "s")], "0.10.0")


def run_worker(expected: str, pairs: list[Pair]) -> subprocess.CompletedProcess:
    payload = "".join(json.dumps(pair.__dict__) + "\n" for pair in pairs)
    return subprocess.run([sys.executable, "-I", str(replay.WORKER), expected], input=payload,
                          text=True, capture_output=True, check=False)


def test_worker_protocol_against_the_installed_validator():
    pytest.importorskip("linkml_reference_validator")
    from importlib.metadata import version

    installed = version("linkml-reference-validator")
    pairs = [Pair(0, "PMID:1", "Alpha binds beta", ABSTRACT), Pair(1, "PMID:1", "Delta was absent", ABSTRACT)]
    completed = run_worker(installed, pairs)
    assert completed.returncode == 0, completed.stderr
    run = replay.parse_worker_output(completed.stdout, pairs, installed)
    assert run.results == {0: (True, "match"), 1: (False, run.results[1][1])}
    assert run.results[1][1] != "match"
    assert "Alpha" not in completed.stdout and "Delta" not in completed.stdout


def test_worker_refuses_a_different_validator_version():
    pytest.importorskip("linkml_reference_validator")
    completed = run_worker("0.0.0", [Pair(0, "PMID:1", "Alpha binds beta", ABSTRACT)])
    assert completed.returncode == 2 and completed.stdout == ""
    assert "expected 0.0.0" in completed.stderr


def test_worker_refuses_network_once_blocked():
    code = (
        "import importlib.util, socket, sys\n"
        "spec = importlib.util.spec_from_file_location('w', sys.argv[1])\n"
        "worker = importlib.util.module_from_spec(spec); spec.loader.exec_module(worker)\n"
        "worker.block_network()\n"
        "for attempt in (lambda: socket.create_connection(('127.0.0.1', 9)),\n"
        "                lambda: socket.getaddrinfo('localhost', 80),\n"
        "                lambda: socket.socket().connect(('127.0.0.1', 9))):\n"
        "    try:\n"
        "        attempt()\n"
        "    except OSError as exc:\n"
        "        print(exc)\n"
    )
    completed = subprocess.run([sys.executable, "-I", "-c", code, str(replay.WORKER)],
                               text=True, capture_output=True, check=True)
    assert completed.stdout.splitlines() == ["network access is disabled in the replay worker"] * 3


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                           "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_cli_writes_tables_for_a_manifest_mech(tmp_path, capsys):
    root = mech(tmp_path / "HabitatMech", [item for item, _, _ in ITEMS], "data/habitats/r.yaml")
    (root / "curation").mkdir()
    (root / "curation/evidence_known_findings.tsv").write_text(LEDGER)
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Offline fixture")
    git(root, "config", "user.email", "offline-fixture.invalid")
    git(root, "remote", "add", "origin", "https://github.com/CultureBotAI/HabitatMech.git")
    git(root, "add", ".")
    git(root, "commit", "-m", "Synthetic records")
    matcher = FakeMatcher({item["snippet"]: answer for item, _, answer in ITEMS if answer})
    out = tmp_path / "out"
    code = replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(out)],
                       matcher=matcher)
    assert code == 0
    summary = json.loads((out / "evidence_replay_habitatmech.json").read_text())
    assert summary["revision"] == git(root, "rev-parse", "HEAD")
    assert (summary["gate_ok"]["match"], summary["gate_ok"]["no_match"]) == (1, 1)
    rows = (out / "evidence_replay_habitatmech.tsv").read_text().splitlines()
    assert len(rows) == 1 + len(ITEMS)
    assert "Alpha" not in "\n".join(rows)
    assert "| 2 | 1 | 1 |" in (out / "evidence_replay_habitatmech.md").read_text()
    assert "gate OK 2 -> validator match 1, no match 1" in capsys.readouterr().out


def test_cli_refuses_a_mech_without_the_gate(tmp_path, capsys):
    code = replay.main(["--mech", "taxonmech", "--root", str(tmp_path), "--output-dir", str(tmp_path / "o")],
                       matcher=FakeMatcher({}))
    assert code == 2
    assert "not enabled" in capsys.readouterr().err
