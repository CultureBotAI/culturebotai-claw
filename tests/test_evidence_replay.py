"""Offline contrasts for replaying the quote gate through the validator's matcher.

Every fixture is synthetic. The matcher is injected, so no test installs or
fetches anything; the worker tests run the validator the dev extra installs.
"""
from __future__ import annotations

import errno
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import yaml

from kg_microbe_evidence import EvidenceConfig, EvidenceError, replay, reports
from kg_microbe_evidence.replay import MatchRun, Pair

ABSTRACT = "Alpha binds beta in synthetic cells. The reactivation of gamma was rapid."
CACHE = (f"# PMID:1\n\n**Title:** A synthetic title.\n\n## Abstract\n\n{ABSTRACT}\n\n"
         "## Curator notes\nAn invented note that is not source text.\n")
# Gate verdict, then what the injected matcher answers for the raw quote.
# Rows the gate did not compare sit between compared ones, so a compared row's
# position among the pairs never equals its row number; neighbouring compared
# rows get different answers; and OK and SNIPPET_NOT_IN_SOURCE have different
# item, match and no-match counts (3/2/1 against 4/1/3).
ITEMS = [
    ({"reference": "PMID:2", "snippet": "Alpha binds beta"}, "MISSING_CACHE", None),
    ({"reference": "PMID:1", "snippet": "Alpha  binds\nbeta"}, "OK", (True, "match")),
    ({"reference": "PMID:1", "snippet": "Delta was absent"}, "SNIPPET_NOT_IN_SOURCE", (False, "part_not_found")),
    ({"snippet": "Gamma was rapid"}, "MISSING_REFERENCE", None),
    ({"reference": "PMID:1", "snippet": "Alpha binds [the] beta"}, "SNIPPET_NOT_IN_SOURCE", (True, "match")),
    ({"reference": "PMID:1"}, "NO_QUOTE", None),
    ({"reference": "PMID:1", "snippet": "activation of gamma"}, "OK", (False, "inside_longer_word")),
    ({"reference": "PMID:1", "snippet": "binds beta in synthetic"}, "OK", (True, "match")),
    ({"reference": "PMID:1", "snippet": "Epsilon was present"}, "SNIPPET_NOT_IN_SOURCE", (False, "part_not_found")),
    ({"reference": "PMID:1", "snippet": "Zeta"}, "SNIPPET_NOT_IN_SOURCE", (False, "too_short")),
]
COMPARED_ROWS = [1, 2, 4, 6, 7, 8, 9]
CONFIG = EvidenceConfig("references_cache", reference_fields=("reference",), snippet_fields=("snippet",))
LEDGER = "record\treference\tverdict\tquote_sha256\tissue\n"
HEADER = {"validator": replay.VALIDATOR, "version": "fake", "python": "3.0.0-fake",
          "distributions": {"linkml-reference-validator": "fake"}}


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
        return MatchRun(HEADER, {pair.id: self.answers[pair.quote] for pair in pairs})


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
    assert summary["gate_ok"] == {"items": 3, "match": 2, "no_match": 1,
                                  "no_match_reasons": {"inside_longer_word": 1}}
    assert summary["gate_failing"] == {
        "SNIPPET_NOT_IN_SOURCE": {"items": 4, "match": 1, "no_match": 3,
                                  "no_match_reasons": {"part_not_found": 2, "too_short": 1}},
        "not_compared": {"MISSING_REFERENCE": 1, "MISSING_CACHE": 1},
    }
    # Each answer lands on the row it was given for, not on the row at its position.
    assert [(row["replay"], row["reason"]) for row in summary["rows"]] == [
        ("not_compared", ""), ("match", "match"), ("no_match", "part_not_found"), ("not_compared", ""),
        ("match", "match"), ("not_compared", ""), ("no_match", "inside_longer_word"), ("match", "match"),
        ("no_match", "part_not_found"), ("no_match", "too_short")]
    assert [row["quote_bearing"] for row in summary["rows"]] == ["yes"] * 5 + ["no"] + ["yes"] * 4


def test_matcher_gets_the_raw_quote_and_only_the_abstract_body(fixture):
    root, matcher = fixture
    replay.replay(*replay.collect(root, ["data/*.yaml"], CONFIG), matcher)
    (pairs,) = matcher.calls
    assert [pair.id for pair in pairs] == COMPARED_ROWS  # row numbers, not positions
    assert pairs[0].quote == "Alpha  binds\nbeta"  # not normalized on claw's side
    assert {pair.source for pair in pairs} == {ABSTRACT}
    assert {pair.reference for pair in pairs} == {"PMID:1"}


def test_replay_guide_doi_example_uses_one_raw_quote_and_only_the_abstract(tmp_path):
    reference = "DOI:10.1000/abc.def"
    root = mech(tmp_path, [
        {"reference": reference, "snippet": "Area in m²", "excerpt": "Area in m2"},
        {"reference": reference, "snippet": "Synthetic title"},
    ])
    cache = root / "references_cache/DOI_10.1000%2Fabc.def.md"
    cache.write_text(f"# {reference}\n\n**Title:** Synthetic title\n\n## Abstract\n\nArea in m2.\n")

    report, pairs, _ = replay.collect(root, ["data/*.yaml"], EvidenceConfig("references_cache"))
    assert [row["verdict"] for row in report["results"]] == ["OK", "SNIPPET_NOT_IN_SOURCE"]
    assert pairs == [Pair(0, reference, "Area in m²", "Area in m2."),
                     Pair(1, reference, "Synthetic title", "Area in m2.")]

    guide = (Path(__file__).parents[1] / "docs/guides/EVIDENCE_REFERENCE_VALIDATION.md").read_text()
    section = guide.split("### Replaying the comparison", 1)[1].split("\n### ", 1)[0]
    assert cache.name in section
    assert "DOI_10.1000_abc.def.md" in section


@pytest.mark.parametrize(("row", "field", "value", "message"), [
    (1, "quote_sha256", "0" * 64, "quote does not hash"),
    (1, "cache_sha256", "0" * 64, "cache does not hash"),
    (1, "verdict", "SNIPPET_NOT_IN_SOURCE", "does not reproduce the gate verdict"),
    (2, "verdict", "OK", "does not reproduce the gate verdict"),
    (1, "location", "$.evidence[99]", "changed after the gate read it"),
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


@pytest.mark.parametrize("damage", ["omit", "duplicate", "extra"])
def test_only_one_pair_per_compared_row(fixture, damage):
    root, matcher = fixture
    report, pairs, bearing = replay.collect(root, ["data/*.yaml"], CONFIG)
    if damage == "omit":
        pairs.pop(0)  # An OK row is still in the report.
    elif damage == "duplicate":
        pairs.append(pairs[0])
    else:
        pairs.append(Pair(0, "PMID:2", pairs[0].quote, ABSTRACT))
    with pytest.raises(EvidenceError, match="one pair"):
        replay.replay(report, pairs, bearing, matcher)
    assert not matcher.calls


def test_excused_verdict_is_not_labelled_a_failure(fixture):
    root, matcher = fixture
    report, pairs, bearing = replay.collect(root, ["data/*.yaml"], CONFIG)
    report["results"][2]["known_issue"] = "recorded-issue"
    summary = replay.replay(report, pairs, bearing, matcher)
    files = replay.render(dict(summary, mech="fixture", repository="o/r", revision="0" * 40,
                               input_state="checkout working tree", working_tree_dirty=False))
    assert "recorded-issue" in files["tsv"]
    assert "non-OK" in files["md"] and "failing" not in files["md"]


def test_injected_matcher_cannot_contradict_the_reason(fixture):
    root, matcher = fixture
    matcher.answers[ITEMS[1][0]["snippet"]] = (False, "match")
    with pytest.raises(EvidenceError, match="reason"):
        replay.replay(*replay.collect(root, ["data/*.yaml"], CONFIG), matcher)


def test_repeated_display_locations_keep_each_occurrence(fixture):
    root, matcher = fixture
    first, second = [ITEMS[i][0] for i in (0, 1)], [ITEMS[i][0] for i in (5, 2)]
    (root / "data/r.yaml").write_text(yaml.safe_dump(
        {"a.b": {"evidence": first}, "a": {"b": {"evidence": second}}}, sort_keys=False))
    summary = replay.replay(*replay.collect(root, ["data/*.yaml"], CONFIG), matcher)
    assert [row["quote_bearing"] for row in summary["rows"]] == ["yes", "yes", "no", "yes"]
    assert summary["gate_failing"]["not_compared"] == {"MISSING_CACHE": 1}
    (pairs,) = matcher.calls
    assert [(pair.id, pair.quote) for pair in pairs] == [(1, first[1]["snippet"]), (3, second[1]["snippet"])]


@pytest.mark.parametrize("replacement", ['evidence: [MARKER', 'evidence: [MARKER, MARKER]'])
def test_changed_record_exits_two_without_printing_yaml(tmp_path, monkeypatch, capsys, replacement):
    root = habitat_checkout(tmp_path)
    real = replay.validate_corpus

    def changed(*args, **kwargs):
        report = real(*args, **kwargs)
        (root / "data/habitats/r.yaml").write_text(replacement)
        return report

    monkeypatch.setattr(replay, "validate_corpus", changed)
    out = tmp_path / "out"
    assert replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(out)]) == 2
    err = capsys.readouterr().err
    assert "data/habitats/r.yaml" in err and "MARKER" not in err
    assert not out.exists()


def test_recursive_record_contributes_no_partial_rows(tmp_path, capsys):
    root = habitat_checkout(tmp_path, {
        "data/habitats/recursive.yaml": "evidence:\n- &item\n  snippet: invented\n  loop: *item\n",
    })
    code, files = run_cli(tmp_path, root)
    assert code == 2
    assert "could not be read" in capsys.readouterr().err
    summary = json.loads(files["json"])
    assert summary["unreadable_records"] == [
        {"record": "data/habitats/recursive.yaml", "line": None, "column": None}]
    assert summary["evidence_items"] == len(ITEMS)
    assert summary["quote_bearing_items"] == len(ITEMS) - 1
    assert summary["gate_verdicts"]["MISSING_REFERENCE"] == 1
    assert summary["gate_failing"]["not_compared"] == {"MISSING_REFERENCE": 1, "MISSING_CACHE": 1}
    assert "recursive.yaml" not in files["tsv"]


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
    assert summary["gate_failing"]["not_compared"] == {"MISSING_CACHE": 1}
    rendered = replay.render({"mech": "m", "repository": "o/r", "revision": "0" * 40,
                              "input_state": "checkout working tree", "working_tree_dirty": False, **summary})
    assert rendered["tsv"].splitlines()[0].split("\t") == list(replay.TSV_COLUMNS)
    assert "Matcher: linkml-reference-validator not run." in rendered["md"].splitlines()


def test_worker_runs_isolated_with_the_requested_validator():
    command = replay.worker_command("0.10.0")
    assert command[:4] == ["uv", "run", "--isolated", "--no-project"]
    assert command[command.index("--with") + 1] == "linkml-reference-validator==0.10.0"
    assert command[-4:] == ["python", "-I", str(replay.WORKER), "0.10.0"]
    assert "--python" not in command
    assert replay.worker_command("0.10.0", "3.13")[6:8] == ["--python", "3.13"]


GOOD_HEADER = ('{"validator": "linkml-reference-validator", "version": "0.10.0", "python": "3.13.0", '
               '"distributions": {"linkml-reference-validator": "0.10.0"}}\n')


@pytest.mark.parametrize(("text", "message"), [
    ('{"validator": "linkml-reference-validator", "version": "0.2.1"}\n', "did not report"),
    ('{"validator": "linkml-reference-validator", "version": "0.10.0", "python": "3.13.0"}\n'
     '{"id": 0, "found": true, "reason": "match"}\n', "Python version and distributions"),
    ('{"validator": "linkml-reference-validator", "version": "0.10.0", '
     '"distributions": {"linkml-reference-validator": "0.10.0"}}\n'
     '{"id": 0, "found": true, "reason": "match"}\n', "Python version and distributions"),
    (GOOD_HEADER + '{"id": 0, "found": true, "reason": "match"}\n{"id": 0, "found": true, "reason": "match"}\n',
     "malformed or repeated"),
    (GOOD_HEADER + '{"id": 0, "found": "yes", "reason": "match"}\n', "malformed or repeated"),
    (GOOD_HEADER.replace('"linkml-reference-validator": "0.10.0"', '"linkml-reference-validator": 10')
     + '{"id": 0, "found": true, "reason": "match"}\n', "Python version and distributions"),
    ("[]", "did not report"),
    (GOOD_HEADER + "null", "malformed or repeated"),
    (GOOD_HEADER + '{"id": [], "found": true, "reason": "match"}', "malformed or repeated"),
    (GOOD_HEADER, "every pair"),
])
def test_worker_output_must_answer_each_pair_once(text, message):
    with pytest.raises(EvidenceError, match=message):
        replay.parse_worker_output(text, [Pair(0, "PMID:1", "q", "s")], "0.10.0")


@pytest.mark.parametrize(("found", "reason"), [(False, "match"), (True, "part_not_found")])
def test_contradictory_match_reason_is_refused(found, reason):
    reply = json.dumps({"id": 0, "found": found, "reason": reason})
    with pytest.raises(EvidenceError, match="reason"):
        replay.parse_worker_output(GOOD_HEADER + reply, [Pair(0, "PMID:1", "q", "s")], "0.10.0")


def test_worker_output_keeps_the_header_it_was_given():
    run = replay.parse_worker_output(GOOD_HEADER + '{"id": 0, "found": true, "reason": "match"}\n',
                                     [Pair(0, "PMID:1", "q", "s")], "0.10.0")
    assert run.validator["python"] == "3.13.0"
    assert run.validator["distributions"] == {"linkml-reference-validator": "0.10.0"}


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
    # The header records the interpreter and what was importable, as run.
    assert run.validator["python"] == platform.python_version()
    assert run.validator["python_implementation"] == platform.python_implementation()
    assert run.validator["distributions"]["linkml-reference-validator"] == installed
    assert run.validator["distributions"]["pyyaml"] == version("PyYAML")


def test_worker_refuses_a_different_validator_version():
    pytest.importorskip("linkml_reference_validator")
    completed = run_worker("0.0.0", [Pair(0, "PMID:1", "Alpha binds beta", ABSTRACT)])
    assert completed.returncode == 2 and completed.stdout == ""
    assert "expected 0.0.0" in completed.stderr


def test_block_network_refuses_each_named_call():
    # Every call the worker's docstring names, in a fresh interpreter. The
    # datagram socket exists before the block, as one made earlier would.
    code = (
        "import _socket, importlib.util, socket, sys, urllib.error, urllib.request\n"
        "spec = importlib.util.spec_from_file_location('w', sys.argv[1])\n"
        "worker = importlib.util.module_from_spec(spec); spec.loader.exec_module(worker)\n"
        "existing = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
        "worker.block_network()\n"
        "local = ('127.0.0.1', 9)\n"
        "attempts = {\n"
        "    'socket.socket': lambda: socket.socket(),\n"
        "    'socket.socketpair': socket.socketpair,\n"
        "    '_socket.socket': lambda: _socket.socket(),\n"
        "    'create_connection': lambda: socket.create_connection(local),\n"
        "    'connect': lambda: existing.connect(local),\n"
        "    'connect_ex': lambda: existing.connect_ex(local),\n"
        "    'sendto': lambda: existing.sendto(b'x', local),\n"
        "    'sendmsg': lambda: existing.sendmsg([b'x'], [], 0, local),\n"
        "    'urlopen': lambda: urllib.request.urlopen('http://127.0.0.1:9/', timeout=1),\n"
        "}\n"
        "for module in (socket, _socket):\n"
        "    for call, arguments in (('getaddrinfo', ('localhost', 80)), ('gethostbyname', ('localhost',)),\n"
        "                            ('gethostbyname_ex', ('localhost',)), ('gethostbyaddr', ('127.0.0.1',)),\n"
        "                            ('getnameinfo', (local, 0))):\n"
        "        attempts[f'{module.__name__}.{call}'] = (\n"
        "            lambda m=module, c=call, a=arguments: getattr(m, c)(*a))\n"
        "for name, attempt in attempts.items():\n"
        "    try:\n"
        "        attempt()\n"
        "        print(name, 'allowed')\n"
        "    except urllib.error.URLError as exc:\n"
        "        print(name, exc.reason)\n"
        "    except OSError as exc:\n"
        "        print(name, exc)\n"
    )
    completed = subprocess.run([sys.executable, "-I", "-c", code, str(replay.WORKER)],
                               text=True, capture_output=True, check=True)
    names = ["socket.socket", "socket.socketpair", "_socket.socket", "create_connection", "connect", "connect_ex", "sendto",
             "sendmsg", "urlopen"] + [f"{module}.{call}" for module in ("socket", "_socket")
                                      for call in ("getaddrinfo", "gethostbyname", "gethostbyname_ex",
                                                   "gethostbyaddr", "getnameinfo")]
    assert completed.stdout.splitlines() == [f"{name} network access is disabled in the replay worker"
                                             for name in names]
    guide = (Path(__file__).parents[1] / "docs/guides/EVIDENCE_REFERENCE_VALIDATION.md").read_text()
    assert "socket.socketpair()" in guide and "asyncio.new_event_loop()" in guide


UV_UNSATISFIABLE = (
    "  \N{MULTIPLICATION SIGN} No solution found when resolving `--with` dependencies:\n"
    "  \N{BOX DRAWINGS LIGHT ARC UP AND RIGHT}\N{BOX DRAWINGS LIGHT HORIZONTAL}"
    "\N{BLACK RIGHT-POINTING TRIANGLE} Because linkml-reference-validator==9.9.9 needs to be\n"
    "      downloaded from a registry, we can conclude that your requirements are unsatisfiable.\n\n"
    "      hint: Packages were unavailable because the network was disabled. When\n"
    "      the network is disabled, registry packages may only be read from the\n      cache.\n")


@pytest.mark.parametrize(("stderr", "line"), [
    (UV_UNSATISFIABLE, "No solution found when resolving `--with` dependencies:"),
    ("warning: Failed to hardlink files; falling back to full copy.\n"
     "replay worker: linkml-reference-validator 0.2.1 is installed; expected 0.10.0\n",
     "replay worker: linkml-reference-validator 0.2.1 is installed; expected 0.10.0"),
    ("Traceback (most recent call last):\n  File \"replay_worker.py\", line 1, in <module>\n"
     "ModuleNotFoundError: No module named 'linkml_reference_validator'\n",
     "ModuleNotFoundError: No module named 'linkml_reference_validator'"),
    ("\n\n", "no diagnostic on stderr"),
])
def test_worker_failure_names_the_line_that_says_what_failed(stderr, line):
    assert replay.worker_diagnostic(stderr) == line


def fake_worker(monkeypatch, code: str) -> None:
    """Stand a plain interpreter in for `uv run ... replay_worker.py`; nothing is installed."""
    monkeypatch.setattr(replay, "worker_command",
                        lambda version, python=None: [sys.executable, "-I", "-c", code])


def test_uv_matcher_dispatch_preserves_pair_ids(monkeypatch):
    fake_worker(monkeypatch, (
        "import json, sys\n"
        "pairs = [json.loads(line) for line in sys.stdin]\n"
        "assert [(p['id'], p['quote']) for p in pairs] == [(9, 'first'), (2, 'second')]\n"
        + f"print({GOOD_HEADER.strip()!r})\n"
        "for p in reversed(pairs):\n"
        "    found = p['quote'] == 'first'\n"
        "    print(json.dumps(dict(id=p['id'], found=found, reason='match' if found else 'part_not_found')))\n"))
    run = replay.uv_matcher()([Pair(9, "PMID:1", "first", ABSTRACT), Pair(2, "PMID:2", "second", ABSTRACT)])
    assert run.results == {9: (True, "match"), 2: (False, "part_not_found")}


def test_run_blocks_network_before_validator_import():
    # Observe the first import in a fresh interpreter without making a network request.
    code = """
import builtins, runpy, socket, sys
worker = runpy.run_path(sys.argv[1])
original = builtins.__import__
def inspect_import(name, *args, **kwargs):
    if name.startswith("linkml_reference_validator"):
        assert socket.socket.__init__ is worker["_refuse"]
        print("blocked")
        raise SystemExit(0)
    return original(name, *args, **kwargs)
builtins.__import__ = inspect_import
worker["run"](worker["version"](worker["DISTRIBUTION"]), [])
"""
    result = subprocess.run([sys.executable, "-I", "-c", code, str(replay.WORKER)],
                            text=True, capture_output=True, check=True)
    assert result.stdout.strip() == "blocked"


@pytest.mark.parametrize(("message", "expected"), [
    ("Text part not found as substring: synthetic", "part_not_found"),
    ("Text part occurs only inside longer words: synthetic", "inside_longer_word"),
    ("Supporting text is empty", "no_quoted_text"),
])
def test_worker_reason_codes_without_a_validator_cache(message, expected):
    from kg_microbe_evidence.replay_worker import reason

    assert reason(False, message) == expected


def test_validator_0_10_0_exact_reasons(cached_validator, monkeypatch):
    monkeypatch.setenv("UV_OFFLINE", "1")
    pairs = [Pair(1, "PMID:1", "Delta was absent", ABSTRACT),
             Pair(4, "PMID:1", "activation of gamma", ABSTRACT),
             Pair(7, "PMID:1", "[editorial note]", ABSTRACT)]
    run = replay.uv_matcher("0.10.0")(pairs)
    assert run.results == {1: (False, "part_not_found"), 4: (False, "inside_longer_word"),
                           7: (False, "no_quoted_text")}


def test_a_failed_worker_reports_the_first_line_of_its_error(monkeypatch):
    fake_worker(monkeypatch, f"import sys; sys.stderr.write({UV_UNSATISFIABLE!r}); sys.exit(1)")
    with pytest.raises(EvidenceError) as raised:
        replay.uv_matcher("0.10.0")([Pair(0, "PMID:1", "q", "s")])
    assert str(raised.value) == "replay worker exited 1: No solution found when resolving `--with` dependencies:"


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                           "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def habitat_checkout(tmp_path: Path, extra: dict[str, str] | None = None) -> Path:
    root = mech(tmp_path / "HabitatMech", [item for item, _, _ in ITEMS], "data/habitats/r.yaml")
    for relative, text in (extra or {}).items():
        (root / relative).write_text(text)
    (root / "curation").mkdir()
    (root / "curation/evidence_known_findings.tsv").write_text(LEDGER)
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Offline fixture")
    git(root, "config", "user.email", "offline-fixture.invalid")
    git(root, "remote", "add", "origin", "https://github.com/CultureBotAI/HabitatMech.git")
    git(root, "add", ".")
    git(root, "commit", "-m", "Synthetic records")
    return root


def test_a_worker_that_does_not_finish_is_stopped_with_what_it_started(tmp_path, monkeypatch, capsys):
    root = habitat_checkout(tmp_path)
    pid_file = tmp_path / "grandchild.pid"
    # Like uv waiting on a lock while a process of its own runs on.
    fake_worker(monkeypatch, (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(60)\n"))
    started = time.monotonic()
    code = replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(tmp_path / "out"),
                        "--worker-timeout", "5"])
    assert code == 2
    assert time.monotonic() - started < 30
    assert "replay worker did not finish within 5 s and was stopped" in capsys.readouterr().err
    assert_stopped(int(pid_file.read_text()))


def process_is_live(pid):
    # A zombie retains its PID until the parent waits, but cannot do more work.
    status = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True)
    if status.returncode == 1 and not status.stdout.strip() and not status.stderr:
        return False
    status.check_returncode()
    return not status.stdout.strip().startswith("Z")


def assert_stopped(pid):
    for _ in range(50):
        if not process_is_live(pid):
            return
        time.sleep(0.1)
    pytest.fail("a worker process is still running")


def test_live_child_and_unreaped_exit_are_distinct():
    with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        assert process_is_live(child.pid)
        child.stdin.close()
        child.stdout.read()  # Wait for EOF without reaping the child.
        assert_stopped(child.pid)


@pytest.mark.parametrize("seconds", ["0", "-1", "nan", "inf", "1e300", "86401"])
def test_worker_timeout_must_be_within_bounds(tmp_path, capsys, seconds):
    # inf or 1e300 would otherwise reach the wait for the worker and overflow there.
    code = replay.main(["--mech", "habitatmech", "--root", str(tmp_path), "--output-dir", str(tmp_path / "o"),
                        "--worker-timeout", seconds], matcher=FakeMatcher({}))
    assert code == 2
    assert "--worker-timeout must be more than 0 and at most 86400 seconds" in capsys.readouterr().err


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_terminated_run_stops_the_worker_and_what_it_started(tmp_path, number):
    pids, errors = tmp_path / "pids", tmp_path / "caller.err"
    worker = ("import os, subprocess, sys, time\n"
              "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
              f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{child.pid}}')\n"
              "time.sleep(60)\n")
    # A runner may ignore these signals, so restore the normal handlers first.
    caller = ("import os, signal, sys\n"
              "from kg_microbe_evidence import replay\n"
              "signal.signal(signal.SIGTERM, signal.SIG_DFL)\n"
              "signal.signal(signal.SIGHUP, signal.SIG_DFL)\n"
              "signal.signal(signal.SIGINT, signal.default_int_handler)\n"
              f"replay.run_worker([sys.executable, '-c', {worker!r}], '', cwd={str(tmp_path)!r},\n"
              "                  env=dict(os.environ), timeout=60)\n")
    # The caller leads a session of its own, so the signal can go to its whole
    # group, as a cancelled job or a closed terminal sends it, without reaching pytest.
    with errors.open("w") as stderr:
        parent = subprocess.Popen([sys.executable, "-c", caller], start_new_session=True,
                                  stdout=subprocess.DEVNULL, stderr=stderr)
    started: list[int] = []
    try:
        for _ in range(300):
            if pids.exists() and len(pids.read_text().split()) == 2:
                started = [int(pid) for pid in pids.read_text().split()]
                break
            if parent.poll() is not None:
                break
            time.sleep(0.1)
        assert started, f"the worker did not start: {errors.read_text()}"
        os.killpg(parent.pid, number)
        status = parent.wait(timeout=30)
        assert_stopped(started[0])
        assert_stopped(started[1])
        if number == signal.SIGINT:
            assert status in (-signal.SIGINT, 128 + signal.SIGINT), errors.read_text()
            assert "KeyboardInterrupt" in errors.read_text()
        else:
            assert status == 128 + number, errors.read_text()
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait()
        if started:  # a failed run leaves them behind
            try:
                os.killpg(started[0], signal.SIGKILL)
            except OSError:
                pass


def test_the_handlers_are_in_place_only_while_the_worker_runs(tmp_path, monkeypatch):
    numbers = (signal.SIGTERM, signal.SIGHUP)
    during = {}
    communicate = subprocess.Popen.communicate

    def watched(self, *args, **kwargs):
        during.update({number: signal.getsignal(number) for number in numbers})
        return communicate(self, *args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "communicate", watched)
    previous = {number: signal.getsignal(number) for number in numbers}
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # as under nohup
    try:
        stdout = replay.run_worker([sys.executable, "-c", "print('answered')"], "", cwd=str(tmp_path),
                                   env=dict(os.environ), timeout=60)
        after = {number: signal.getsignal(number) for number in numbers}
    finally:
        for number, handler in previous.items():
            if handler is not None:
                signal.signal(number, handler)
    assert stdout == "answered\n"
    assert callable(during[signal.SIGTERM])
    assert during[signal.SIGHUP] is signal.SIG_IGN  # an ignored signal stays ignored
    assert after == {signal.SIGTERM: signal.SIG_DFL, signal.SIGHUP: signal.SIG_IGN}


def test_from_another_thread_the_worker_runs_without_handlers(tmp_path):
    outcome: list[object] = []

    def call():
        try:
            outcome.append(replay.run_worker([sys.executable, "-c", "print('answered')"], "",
                                             cwd=str(tmp_path), env=dict(os.environ), timeout=60))
        except BaseException as exc:  # reported below, not lost in the thread
            outcome.append(exc)

    thread = threading.Thread(target=call)
    thread.start()
    thread.join(60)
    assert outcome == ["answered\n"]


def test_a_group_left_only_by_its_exited_leader_still_reports_the_timeout(tmp_path, monkeypatch):
    pid_file = tmp_path / "escaped.pid"
    # The leader exits at once, while a process it started in a session of its
    # own keeps the pipes open, so the timeout expires after the leader is gone.
    command = [sys.executable, "-c", (
        "import subprocess, sys\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "start_new_session=True)\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n")]

    def refused(pgid, number):  # what macOS's killpg raises for that group
        raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))

    monkeypatch.setattr(replay.os, "killpg", refused)
    try:
        with pytest.raises(EvidenceError, match="did not finish within 1 s"):
            replay.run_worker(command, "", cwd=str(tmp_path), env=dict(os.environ), timeout=1)
    finally:
        if pid_file.exists() and pid_file.read_text():
            os.kill(int(pid_file.read_text()), signal.SIGKILL)


def run_cli(tmp_path: Path, root: Path) -> tuple[int, dict[str, str]]:
    matcher = FakeMatcher({item["snippet"]: answer for item, _, answer in ITEMS if answer})
    out = tmp_path / "out"
    code = replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(out)],
                       matcher=matcher)
    return code, {suffix: (out / f"evidence_replay_habitatmech.{suffix}").read_text()
                  for suffix in ("tsv", "json", "md")}


@pytest.mark.parametrize("change", ["tracked", "staged", "untracked"])
def test_replay_reports_working_tree_state(tmp_path, change):
    root = habitat_checkout(tmp_path)
    _, clean = run_cli(tmp_path, root)
    path = root / "data/habitats" / ("new.yaml" if change == "untracked" else "r.yaml")
    with path.open("a") as stream:
        stream.write("# local edit\n")
    if change == "staged":
        git(root, "add", str(path))
    _, changed = run_cli(tmp_path, root)
    for files, dirty in ((clean, False), (changed, True)):
        summary = json.loads(files["json"])
        assert summary["revision"] == git(root, "rev-parse", "HEAD")
        assert summary["working_tree_dirty"] is dirty
        assert ("Working tree is modified." if dirty else "Working tree is clean.") in files["md"]


EXPLAIN = Path(__file__).parents[1] / "scripts/adhoc/explain_replay_ok_no_match_20261209.py"


@pytest.fixture
def explanation_command(tmp_path):
    root = habitat_checkout(tmp_path)
    run_cli(tmp_path, root)
    tsv = tmp_path / "out/evidence_replay_habitatmech.tsv"
    return [sys.executable, str(EXPLAIN), "pairs", "--root", str(root), "--mech", "habitatmech",
            "--tsv", str(tsv)]


@pytest.mark.parametrize("field", ["quote_sha256", "cache_sha256"])
def test_explanation_checks_both_hashes_before_printing(explanation_command, field):
    tsv = Path(explanation_command[-1])
    header, *lines = tsv.read_text().splitlines()
    fields = header.split("\t")
    rows = [line.split("\t") for line in lines]
    selected = next(row for row in rows if row[fields.index("gate_verdict")] == "OK"
                    and row[fields.index("replay")] == "no_match")
    selected[fields.index(field)] = "0" * 64
    tsv.write_text(header + "\n" + "".join("\t".join(row) + "\n" for row in rows))
    result = subprocess.run(explanation_command, capture_output=True, text=True)
    assert result.returncode and not result.stdout and "hash" in result.stderr


@pytest.mark.parametrize("column,first,last", [
    ("replay", "match", "no_match"),
    ("replay", "no_match", "match"),
    ("reason", "match", "inside_longer_word"),
])
def test_explanation_refuses_duplicate_columns_before_selection(explanation_command, column, first, last):
    tsv = Path(explanation_command[-1])
    header, *lines = tsv.read_text().splitlines()
    fields = header.split("\t")
    rows = (line.split("\t") for line in lines)
    row = next(values for values in rows if values[fields.index("gate_verdict")] == "OK")
    row[fields.index(column)] = first
    tsv.write_text(f"{header}\t{column}\n" + "\t".join([*row, last]) + "\n")

    result = subprocess.run(explanation_command, capture_output=True)
    assert result.returncode and not result.stdout
    assert result.stderr == b"pairs: invalid TSV at line 1\n"


@pytest.mark.parametrize("problem,diagnostic", [
    ("missing", "pairs: cannot read replay TSV"),
    ("commondir", "pairs: cannot read checkout"),
    ("root", "pairs: cannot read checkout"),
    ("columns", "pairs: invalid TSV at line 1"),
    ("encoding", "pairs: invalid TSV at line 2"),
])
def test_explanation_pairs_hide_input_paths(explanation_command, tmp_path, problem, diagnostic):
    private = tmp_path / "private-path-marker"
    tsv = Path(explanation_command[-1])
    if problem == "missing":
        explanation_command[-1] = str(private)
    elif problem == "root":
        explanation_command[explanation_command.index("--root") + 1] = str(private)
    elif problem == "commondir":
        root = Path(explanation_command[explanation_command.index("--root") + 1])
        (root / ".git/commondir").write_bytes(b"")
    elif problem == "columns":
        tsv.write_text("private-path-marker\nbad\n")
    else:
        header = tsv.read_bytes().splitlines()[0]
        tsv.write_bytes(header + b"\nprivate-path-marker\xff\n")

    result = subprocess.run(explanation_command, capture_output=True, text=True)
    assert result.returncode and not result.stdout
    for marker in (str(tmp_path), private.name, str(EXPLAIN), "Traceback"):
        assert marker not in result.stdout + result.stderr
    assert result.stderr.strip() == diagnostic


def test_explanation_pairs_refuse_terminal_and_regular_file(explanation_command, tmp_path):
    master, terminal = os.openpty()
    try:
        result = subprocess.run(explanation_command, stdout=terminal, stderr=subprocess.PIPE)
        assert result.returncode and b"pipe" in result.stderr
    finally:
        os.close(terminal)
        os.close(master)
    with (tmp_path / "output").open("wb") as output:
        result = subprocess.run(explanation_command, stdout=output, stderr=subprocess.PIPE)
        assert result.returncode and b"pipe" in result.stderr and output.tell() == 0


def test_explanation_refuses_wrong_version_before_reading(monkeypatch):
    from scripts.adhoc import explain_replay_ok_no_match_20261209 as helper

    monkeypatch.setattr("importlib.metadata.version", lambda name: "0.2.1")
    with pytest.raises(SystemExit, match="0.10.0"):
        helper.explain(None)


@pytest.fixture(scope="module")
def cached_validator():
    if not shutil.which("uv"):
        pytest.skip("uv is unavailable")
    command = [*replay.worker_command("0.10.0")[:-4], "python", "-I"]
    probe = subprocess.run([*command, "-c", "import linkml_reference_validator"],
                           env={**os.environ, "UV_OFFLINE": "1"}, capture_output=True, timeout=120)
    if probe.returncode:
        pytest.skip("validator 0.10.0 is unavailable in the offline uv cache")
    return command


@pytest.mark.parametrize("bad", [
    b'{"quote":"private-marker"',
    b'{"quote":"private-marker\xff","source":"s","record":"r","location":"l"}',
    b'{"source":"private-marker"}',
    b'{"quote":null,"source":"private-marker","record":"r","location":"l"}',
    br'{"quote":"q","source":"s","record":"private-marker\ud800","location":"l"}',
], ids=["truncated", "encoding", "missing-field", "wrong-type", "surrogate"])
def test_explanation_json_error_has_only_stage_and_line(cached_validator, bad):
    first = {"record": "r", "location": "l", "quote": "Alpha binds beta", "source": ABSTRACT}
    result = subprocess.run([*cached_validator, str(EXPLAIN), "explain"],
                            input=json.dumps(first).encode() + b"\n" + bad + b"\n",
                            capture_output=True, env={**os.environ, "UV_OFFLINE": "1"})
    assert result.returncode
    for marker in (b"private-marker", str(EXPLAIN).encode(), b"Traceback"):
        assert marker not in result.stdout + result.stderr
    assert json.loads(result.stdout)["record"] == "r"
    assert result.stderr.strip() == b"explain: invalid JSON pair at line 2"


@pytest.mark.parametrize("options", [[], ["--show-private-text"]])
def test_explanation_emits_utf8_with_ascii_stdout(cached_validator, options):
    item = {"record": "café.yaml", "location": "$.note", "quote": "Alpha [été] binds beta", "source": ABSTRACT}
    # The isolated interpreter ignores PYTHONIOENCODING. Set the stream directly.
    launcher = ("import runpy, sys; sys.argv.pop(0); sys.stdout.reconfigure(encoding='ascii'); "
                "runpy.run_path(sys.argv[0], run_name='__main__')")
    result = subprocess.run([*cached_validator, "-c", launcher, str(EXPLAIN), "explain", *options],
                            input=json.dumps(item).encode() + b"\n", capture_output=True)
    assert result.returncode == 0 and not result.stderr
    assert "café.yaml".encode() in result.stdout
    row = json.loads(result.stdout.decode("utf-8"))
    assert row["record"] == item["record"]
    assert row.get("bracket_spans") == (["[été]"] if options else None)


def test_explanation_piped_pair(explanation_command, cached_validator):
    pairs = subprocess.run(explanation_command, capture_output=True, check=True)
    result = subprocess.run([*cached_validator, str(EXPLAIN), "explain"], input=pairs.stdout,
                            env={**os.environ, "UV_OFFLINE": "1"}, capture_output=True, check=True)
    assert json.loads(result.stdout)["failing_parts"] == [
        {"part_index": 0, "normalized_length": len("activation of gamma"), "plain_substring": True}]
    assert b"activation of gamma" not in result.stdout
    assert ABSTRACT.encode() not in result.stdout


def test_explanation_hides_private_text_unless_requested(cached_validator):
    marker = "bracketsecret" * 14
    missing = "unmatchedword" * 11
    quote = f"Alpha [{marker}] binds beta ... {missing} ... activation of gamma"
    item = {"record": "r", "location": "l", "quote": quote, "source": ABSTRACT}

    def run(*options):
        return subprocess.run([*cached_validator, str(EXPLAIN), "explain", *options],
                              input=json.dumps(item) + "\n", text=True, capture_output=True,
                              env={**os.environ, "UV_OFFLINE": "1"}, check=True)

    default = run()
    for fragment in ("bracketsecret", "unmatchedword", "activation of gamma", "synthetic cells"):
        assert fragment not in default.stdout + default.stderr
    assert json.loads(default.stdout) == {
        "record": "r", "location": "l", "ellipsis": True, "bracket_count": 1,
        "bracket_positions": [[quote.index("["), quote.index("]") + 1]],
        "part_count": 3, "failing_part_count": 2,
        "failing_parts": [
            {"part_index": 1, "normalized_length": len(missing), "plain_substring": False},
            {"part_index": 2, "normalized_length": len("activation of gamma"), "plain_substring": True},
        ],
    }
    private = json.loads(run("--show-private-text").stdout)
    assert private["bracket_spans"] == [f"[{marker}]"]
    assert [p["normalized_part"] for p in private["failing_parts"]] == [
        missing[:120], "activation of gamma"]


def test_explanation_argument_error_hides_private_path(tmp_path):
    private = tmp_path / "private-argument-marker"
    result = subprocess.run([sys.executable, str(EXPLAIN), "pairs", "--table", str(private)],
                            text=True, capture_output=True)
    assert result.returncode == 2 and not result.stdout
    assert private.name not in result.stderr
    assert "--help" in result.stderr


def test_explanation_private_text_requires_explicit_option():
    command = [sys.executable, str(EXPLAIN)]
    help_text = subprocess.run([*command, "--help"], check=True, text=True, capture_output=True).stdout
    assert "--show-private-text" in help_text
    assert "bracketed" in help_text and "normalized" in help_text and "120" in help_text
    for args in (["explain", "--show-private"], ["pairs", "--show-private-text"]):
        result = subprocess.run([*command, *args], input=b"", capture_output=True)
        assert result.returncode == 2 and not result.stdout


def test_cli_writes_tables_for_a_manifest_mech(tmp_path, capsys):
    root = habitat_checkout(tmp_path)
    code, files = run_cli(tmp_path, root)
    assert code == 0
    summary = json.loads(files["json"])
    assert summary["revision"] == git(root, "rev-parse", "HEAD")
    assert summary["input_state"] == "checkout working tree"
    assert (summary["gate_ok"]["items"], summary["gate_ok"]["match"], summary["gate_ok"]["no_match"]) == (3, 2, 1)
    assert summary["validator"] == HEADER  # the worker's header, interpreter and distributions included
    assert summary["unreadable_records"] == []
    rows = files["tsv"].splitlines()
    assert len(rows) == 1 + len(ITEMS)
    assert "Alpha" not in "\n".join(rows)
    md = files["md"].splitlines()
    assert md[md.index("| Gate OK | Validator match | Validator no match |") + 2] == "| 3 | 2 | 1 |"
    failing = md.index("| Gate verdict | Items | Validator match | Validator no match |")
    assert md[failing + 2:failing + 5] == ["| SNIPPET_NOT_IN_SOURCE | 4 | 1 | 3 |",
                                           "| MISSING_REFERENCE | 1 | not compared | |",
                                           "| MISSING_CACHE | 1 | not compared | |"]
    assert "no source text" not in files["md"]
    assert f"Repository CultureBotAI/HabitatMech at {summary['revision']}; input: checkout working tree." in md
    assert "Matcher: linkml-reference-validator fake on Python 3.0.0-fake." in md
    assert ("gate OK 3 -> validator match 2, no match 1; SNIPPET_NOT_IN_SOURCE 4 -> validator match 1, no match 3"
            in capsys.readouterr().out)


def test_unreadable_records_are_reported_by_path_and_position_only(tmp_path, capsys):
    root = habitat_checkout(tmp_path, {
        "data/habitats/duplicate.yaml": ("id: R2\nevidence:\n  - reference: PMID:1\n"
                                         "    snippet: MARKER-one\n    snippet: MARKER-two\n"),
        "data/habitats/unterminated.yaml": 'id: R3\nevidence:\n  - reference: PMID:1\n    snippet: "MARKER-open\n',
    })
    code, files = run_cli(tmp_path, root)
    assert code == 2
    assert "2 records could not be read" in capsys.readouterr().err
    assert json.loads(files["json"])["unreadable_records"] == [
        {"record": "data/habitats/duplicate.yaml", "line": 5, "column": 5},
        {"record": "data/habitats/unterminated.yaml", "line": 5, "column": 1},
    ]
    for text in files.values():
        assert "MARKER" not in text
        assert "duplicate key" not in text


def test_a_failure_without_a_yaml_position_keeps_the_path_only():
    assert replay.unreadable_records([{"record": "data/x.yaml", "error": "record must be a regular file"}]) == [
        {"record": "data/x.yaml", "line": None, "column": None}]


def test_cli_refuses_a_mech_without_the_gate(tmp_path, capsys):
    code = replay.main(["--mech", "taxonmech", "--root", str(tmp_path), "--output-dir", str(tmp_path / "o")],
                       matcher=FakeMatcher({}))
    assert code == 2
    assert "not enabled" in capsys.readouterr().err


@pytest.mark.parametrize("hazard", ["symlink", "dangling", "hardlink", "tracked", "deleted", "directory"])
@pytest.mark.parametrize("suffix", ["tsv", "json", "md"])
def test_replay_preflights_the_whole_set_before_replacing_any_file(tmp_path, hazard, suffix):
    root = habitat_checkout(tmp_path)
    cache = root / "references_cache/PMID_1.md"
    before = cache.read_bytes()
    # Include a checkout other than the Mech and a tracked file missing from disk.
    assert run_cli(tmp_path, root)[0] == 0
    out = tmp_path / "out"
    destinations = {p.suffix[1:]: p for p in out.iterdir()}
    for p in destinations.values():
        p.write_text("previous")
    target = destinations[suffix]
    if hazard in ("tracked", "deleted"):
        git(out, "init", "-b", "main")
        git(out, "add", target.name)
        git(out, "-c", "user.name=Fixture", "-c", "user.email=test.invalid", "commit", "-m", "report")
        if hazard == "deleted":
            target.unlink()
    else:
        target.unlink()
        if hazard == "directory":
            target.mkdir()
        elif hazard == "hardlink":
            target.hardlink_to(cache)
        else:
            target.symlink_to(cache if hazard == "symlink" else tmp_path / "missing")
    result = replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(out)],
                         matcher=FakeMatcher({item["snippet"]: answer for item, _, answer in ITEMS if answer}))
    assert cache.read_bytes() == before
    assert not (tmp_path / "missing").exists()
    assert result == 2
    assert all(p.read_text() == "previous" for p in destinations.values() if p != target)
    if hazard in ("symlink", "dangling"):
        assert target.is_symlink()
    elif hazard == "hardlink":
        assert target.samefile(cache)
    elif hazard == "tracked":
        assert target.read_text() == "previous"
    elif hazard == "deleted":
        assert not target.exists()


@pytest.mark.parametrize(("original", "other"), [("dir-Σ", "dir-σ"), ("dir-A", "dir-a")])
@pytest.mark.parametrize("deleted", [False, True])
def test_tracked_report_follows_directory_identity(tmp_path, original, other, deleted):
    root = habitat_checkout(tmp_path)
    original_dir = root / original
    original_dir.mkdir()
    target = original_dir / "evidence_replay_habitatmech.md"
    target.write_text("tracked")
    git(root, "add", "--", target.relative_to(root).as_posix())
    git(root, "commit", "-qm", "Tracked report")
    if deleted:
        target.unlink()
    out = root / other
    out.mkdir(exist_ok=True)
    alias = out.samefile(original_dir)
    if not alias:
        (out / target.name).write_text("untracked")

    matcher = FakeMatcher({item["snippet"]: answer for item, _, answer in ITEMS if answer})
    code = replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(out)],
                       matcher=matcher)

    assert code == (2 if alias else 0)
    if deleted:
        assert not target.exists()
    else:
        assert target.read_text() == "tracked"
    if alias:
        assert set(out.iterdir()) == (set() if deleted else {out / target.name})
    else:
        assert (out / target.name).read_text() != "untracked"


@pytest.mark.parametrize("when", ["matching", "staging", "after_first"])
def test_replay_preserves_an_opened_input_moved_to_a_report(tmp_path, monkeypatch, when):
    root = habitat_checkout(tmp_path)
    cache = root / "references_cache/PMID_1.md"
    before = cache.read_bytes()
    out = tmp_path / "out"
    out.mkdir()
    target = out / "evidence_replay_habitatmech.md"
    target.write_text("previous")
    matcher = FakeMatcher({item["snippet"]: answer for item, _, answer in ITEMS if answer})
    replace = os.replace
    stage = reports._write_staged_file

    def move_input():
        replace(cache, target)
        cache.write_bytes(before)  # The path looks unchanged, but now names a different file.

    def compare(pairs):
        if when == "matching":
            move_input()
        return matcher(pairs)

    def write(*args):
        stage(*args)
        if when == "staging" and target.read_bytes() != before:
            move_input()

    def publish(src, dst, **kwargs):
        replace(src, dst, **kwargs)
        if when == "after_first" and dst.endswith(".tsv"):
            move_input()

    monkeypatch.setattr(reports, "_write_staged_file", write)
    monkeypatch.setattr(reports.os, "replace", publish)
    assert replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(out)],
                       matcher=compare) == 2
    assert target.read_bytes() == cache.read_bytes() == before
    assert not list(out.glob(".report-*"))
    if when != "after_first":
        assert list(out.iterdir()) == [target]


def test_recheck_destination_after_input_lookup(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.write_text("input")
    target = tmp_path / "report.md"
    target.write_text("previous")
    opened = reports.file_id(source.stat())
    original_stat = Path.stat

    def lookup(path, **kwargs):
        if path == source and list(tmp_path.glob(".report-*")):
            source.replace(target)
            source.write_text("new file")
        return original_stat(path, **kwargs)

    monkeypatch.setattr(Path, "stat", lookup)
    with pytest.raises(EvidenceError):
        reports.write_reports(tmp_path, "report", {"md": "summary"}, inputs=iter([source]),
                              opened={opened})
    assert target.read_text() == "input"
    assert not list(tmp_path.glob(".report-*"))


def test_replay_refuses_linked_output_directory(tmp_path):
    root = habitat_checkout(tmp_path)
    (tmp_path / "out").symlink_to(root / "references_cache", target_is_directory=True)
    matcher = FakeMatcher({item["snippet"]: answer for item, _, answer in ITEMS if answer})
    assert replay.main(["--mech", "habitatmech", "--root", str(root),
                        "--output-dir", str(tmp_path / "out/subdir")], matcher=matcher) == 2
    assert not (root / "references_cache/subdir").exists()


def test_replay_refuses_untracked_input_and_replaces_ordinary_reports(tmp_path, monkeypatch):
    root = habitat_checkout(tmp_path)
    assert run_cli(tmp_path, root)[0] == 0
    target = tmp_path / "out/evidence_replay_habitatmech.md"
    original = target.stat()
    assert run_cli(tmp_path, root)[0] == 0
    assert not os.path.samestat(original, target.stat())
    # A cache can be untracked. Use a gate row whose input has the report's basename.
    out = root / "workspace"
    out.mkdir()
    cache = out / target.name
    cache.write_text(CACHE)
    collect = replay.collect

    def with_cache(*args):
        report, pairs, flags = collect(*args)
        report["results"][1]["cache_path"] = cache.relative_to(root).as_posix()
        return report, pairs, flags

    monkeypatch.setattr(replay, "collect", with_cache)
    matcher = FakeMatcher({item["snippet"]: answer for item, _, answer in ITEMS if answer})
    assert replay.main(["--mech", "habitatmech", "--root", str(root), "--output-dir", str(out)],
                       matcher=matcher) == 2
    assert cache.read_text() == CACHE
    assert list(out.iterdir()) == [cache]
