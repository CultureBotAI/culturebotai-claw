"""Replay the quote gate's comparisons through linkml-reference-validator's matcher.

A read-only measurement for moving the comparison to the validator later. The
gate still selects every evidence item and decides every verdict, exactly as
`validate_corpus` does. For each item where the gate compared a quote with a
cached abstract (verdict OK or SNIPPET_NOT_IN_SOURCE), the raw quote and the
raw abstract body go to the validator's matcher, which runs in a separate uv
environment (`replay_worker.py`), so claw's own dependency pin is neither used
nor changed. Building that environment may need the package index. Nothing is
normalized here first: what the validator would decide is what gets counted.

Pairs travel over the worker's stdin and stdout, and the validator never reads
a cache of its own. None of the three output files holds quote or abstract
text. The TSV has one row per selected evidence item: the record path, the
item's location, the reference as the gate recorded it, the known-finding
issue, the hashes, the verdicts and a reason code. The JSON summary holds
counts and reason codes, the repository, revision and input state, and the
worker's header (validator version, matching settings, Python version and the
distributions it could import). A record the gate could not read appears there
by its path only, with the line and column when the failure is a YAML error
that gives them; the error message itself is never copied, because a YAML
message quotes the offending line of the record. The Markdown table holds the
same counts, the repository, revision and input state, the validator and
Python versions, and the number of unreadable records.

A disagreement is a finding, not a failure: the command exits 0 whatever the
counts are, and 2 when it cannot vouch for them (unreadable records, a quote or
cache that no longer matches the gate's hash, a worker failure, or a worker that
has not finished within `--worker-timeout` seconds).

    uv run python -m kg_microbe_evidence.replay --mech habitatmech \\
        --root /path/to/HabitatMech --output-dir /path/to/out
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from types import FrameType
from typing import Any

import yaml

from kg_microbe_evidence import (
    CAPABILITY,
    VERDICTS,
    EvidenceConfig,
    EvidenceError,
    FileId,
    bears_quote,
    iter_evidence,
    normalize,
    parse_cache_text,
    read_input_bytes,
    read_input_text,
    validate_corpus,
)
from kg_microbe_evidence.reports import write_reports
from kg_microbe_fleet import FleetManifestError, UniqueKeySafeLoader, load_fleet_manifest
from plugins.repository_settings import RepositoryConfigurationError, RepositoryTarget

VALIDATOR = "linkml-reference-validator"
VALIDATOR_VERSION = "0.10.0"
WORKER = Path(__file__).with_name("replay_worker.py")
# Seconds the worker may take, building its environment included. A cold uv
# cache means downloading the validator and its dependencies first.
WORKER_TIMEOUT = 1800.0
# The longest --worker-timeout accepted, one day. An infinite or huge value
# would overflow the wait for the worker instead of bounding it.
WORKER_TIMEOUT_MAX = 86400.0
# The two verdicts for which the gate compared a quote with source text.
COMPARED = ("OK", "SNIPPET_NOT_IN_SOURCE")
TSV_COLUMNS = ("record", "location", "gate_verdict", "reference", "quote_sha256",
               "cache_path", "cache_sha256", "known_issue", "quote_bearing", "replay", "reason")


@dataclass(frozen=True)
class Pair:
    """One comparison the gate made, as the matcher receives it."""

    id: int
    reference: str
    quote: str
    source: str


@dataclass(frozen=True)
class MatchRun:
    """What the matcher answered, and which validator and settings answered it."""

    validator: Mapping[str, Any]
    results: Mapping[int, tuple[bool, str]]


Matcher = Callable[[Sequence[Pair]], MatchRun]


def first_quote(item: Mapping[str, Any], config: EvidenceConfig) -> str:
    """The quote the gate compared: the first nonempty configured quote slot."""
    for field in config.snippet_fields:
        value = item.get(field)
        if isinstance(value, str) and normalize(value):
            return value
    raise EvidenceError("compared evidence item has no quote")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _recovered_items(root: Path, rows: Sequence[dict[str, Any]], config: EvidenceConfig,
                     opened: set[FileId] | None) -> Iterator[tuple[dict[str, Any], object]]:
    # Use the gate's traversal order. A dotted key and nested keys can have
    # the same display location, so a location cannot identify an occurrence.
    for record, group in groupby(rows, key=lambda row: row["record"]):
        try:
            document = yaml.load(read_input_text(root / record, opened), Loader=UniqueKeySafeLoader)
            items = list(iter_evidence(document, config.evidence_fields))
        except (yaml.YAMLError, RecursionError):
            raise EvidenceError(f"{record}: cannot read YAML after the gate read it") from None
        selected = ((location, item) for location, item in items if config.selects(location))
        for row in group:
            location, item = next(selected, (None, None))
            if location != row["location"]:
                raise EvidenceError(f"{record} {row['location']}: evidence item changed after the gate read it")
            yield row, item
        if next(selected, None) is not None:
            raise EvidenceError(f"{record}: extra evidence after the gate read it")


def collect(root: Path, globs: Sequence[str], config: EvidenceConfig,
            opened: set[FileId] | None = None) -> tuple[dict[str, Any], list[Pair], list[bool]]:
    """Run the gate, then recover the quote and abstract of every compared item.

    Returns the gate's own report, one pair per compared row (its id is the
    row's index in `report["results"]`), and whether each row is quote-bearing.
    Every recovered pair is checked against the gate's row: the quote and the
    cache must hash as the gate recorded, and the gate's comparison of the
    recovered pair must give the gate's verdict. Any difference raises.
    """
    root = root.resolve()
    report = validate_corpus(root, globs, config, opened=opened)
    pairs: list[Pair] = []
    quote_bearing: list[bool] = []
    for index, (row, item) in enumerate(_recovered_items(root, report["results"], config, opened)):
        quote_bearing.append(bears_quote(item, config))
        if row["verdict"] not in COMPARED:
            continue
        where = f"{row['record']} {row['location']}"
        if not isinstance(item, Mapping):
            raise EvidenceError(f"{where}: compared item is no longer an object")
        quote = first_quote(item, config)
        if _sha256(quote.encode()) != row["quote_sha256"]:
            raise EvidenceError(f"{where}: quote does not hash as the gate recorded")
        raw = read_input_bytes(root / row["cache_path"], opened)
        if _sha256(raw) != row["cache_sha256"]:
            raise EvidenceError(f"{where}: cache does not hash as the gate recorded")
        kind, identifier = row["reference"].split(":", 1)
        source = parse_cache_text(raw.decode("utf-8"), kind, identifier)
        if ("OK" if normalize(quote) in normalize(source) else "SNIPPET_NOT_IN_SOURCE") != row["verdict"]:
            raise EvidenceError(f"{where}: recovered pair does not reproduce the gate verdict")
        pairs.append(Pair(index, row["reference"], quote, source))
    return report, pairs, quote_bearing


def worker_command(version: str = VALIDATOR_VERSION, python: str | None = None,
                   script: Path = WORKER) -> list[str]:
    """An ephemeral environment with the validator alone, outside any project."""
    command = ["uv", "run", "--isolated", "--no-project", "--with", f"{VALIDATOR}=={version}"]
    if python:
        command += ["--python", python]
    return [*command, "python", "-I", str(script), version]


def _check_answer(found: bool, reason: str) -> None:
    if not isinstance(found, bool) or not isinstance(reason, str) or found != (reason == "match"):
        raise EvidenceError("replay result contradicts its reason")


def parse_worker_output(text: str, pairs: Sequence[Pair], version: str) -> MatchRun:
    """Read the worker's answer; every pair must be answered exactly once.

    The header must name the validator version asked for, the worker's Python
    version and the distributions it could import, so that every summary
    records what actually answered.
    """
    lines = [json.loads(line) for line in text.splitlines() if line.strip()]
    if (not lines or not isinstance(lines[0], dict)
            or lines[0].get("validator") != VALIDATOR or lines[0].get("version") != version):
        raise EvidenceError(f"replay worker did not report {VALIDATOR} {version}")
    header = lines[0]
    distributions = header.get("distributions")
    if (not isinstance(header.get("python"), str) or not isinstance(distributions, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in distributions.items())):
        raise EvidenceError("replay worker did not report its Python version and distributions")
    results: dict[int, tuple[bool, str]] = {}
    for row in lines[1:]:
        if (not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] in results
                or not isinstance(row.get("found"), bool) or not isinstance(row.get("reason"), str)):
            raise EvidenceError("replay worker returned a malformed or repeated answer")
        found, reason = row["found"], row["reason"]
        _check_answer(found, reason)
        results[row["id"]] = (found, reason)
    if set(results) != {pair.id for pair in pairs}:
        raise EvidenceError("replay worker did not answer every pair exactly once")
    return MatchRun(lines[0], results)


_DECORATION = re.compile(r"^[^\w`'\"(\[<]+")


def worker_diagnostic(stderr: str) -> str:
    """The line of the worker's stderr that says what went wrong.

    uv states its error first and adds hints after it, and the worker's own
    refusal is one line, so this is the first line with a letter or digit in it,
    skipping uv's `warning:` lines and uv's box-drawing decoration. A Python
    traceback states its error last, so after a traceback it is the last line.
    """
    lines = [_DECORATION.sub("", line.strip()) for line in stderr.splitlines()]
    lines = [line for line in lines if line and not line.startswith("warning:")]
    if not lines:
        return "no diagnostic on stderr"
    if any(line.startswith("Traceback (most recent call last)") for line in lines):
        return lines[-1]
    return lines[0]


def _kill_group(process: subprocess.Popen[str]) -> None:
    """Kill every process still in the worker's group; one that left it is out of reach."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # Nothing is left to kill. macOS raises PermissionError rather than
        # ProcessLookupError when the group's only member is the leader that
        # has exited and not yet been waited for.
        pass
    process.wait()


def _exit_on_signal(signum: int, frame: FrameType | None) -> None:
    raise SystemExit(128 + signum)


def _exit_on_termination() -> dict[int, Any]:
    """Make SIGTERM and SIGHUP raise SystemExit; return the handlers replaced.

    By default either signal ends this process at once, and the worker's group,
    in a session of its own, keeps running. Raised as SystemExit, it reaches
    the cleanup in `run_worker`, and the process then exits with 128 plus the
    signal number (143 or 129). Python lets only the main thread set signal
    handlers, so from any other thread nothing is installed and both signals
    keep their previous effect. A signal that is ignored, such as SIGHUP under
    nohup, stays ignored, and one whose handler was not set from Python is left
    alone, because it could not be put back.
    """
    if threading.current_thread() is not threading.main_thread():
        return {}
    replaced: dict[int, Any] = {}
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) not in (signal.SIG_IGN, None):
            replaced[number] = signal.signal(number, _exit_on_signal)
    return replaced


def run_worker(command: Sequence[str], payload: str, *, cwd: str, env: Mapping[str, str],
               timeout: float, label: str = "replay worker",
               failure: Callable[[int, str], EvidenceError] | None = None) -> str:
    """Run the worker in a process group of its own and return its stdout.

    If it has not finished within `timeout` seconds, the group is killed and the
    run fails rather than hanging on a uv lock or a stalled connection to the
    package index. Killing the group stops uv and the processes uv started that
    are still in it; a process that moved to a session or group of its own is
    out of reach. The group is killed on an interrupt too: a terminal's Ctrl-C
    reaches only this process, because the worker's group is not the terminal's
    foreground group. While the worker runs, SIGTERM and SIGHUP lead to the same
    cleanup (`_exit_on_termination` says when they do not), and the previous
    handlers are restored when it returns.

    A private worker supplies its own failure formatter so that arbitrary
    stderr never reaches a replay diagnostic.
    """
    replaced = _exit_on_termination()
    try:
        with subprocess.Popen(list(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, cwd=cwd, env=dict(env),
                              start_new_session=True) as process:
            try:
                stdout, stderr = process.communicate(payload, timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_group(process)
                raise EvidenceError(f"{label} did not finish within {timeout:g} s and was stopped; "
                                    "building its environment may have been waiting on a uv lock or "
                                    "the package index (see --worker-timeout)") from None
            except BaseException:
                _kill_group(process)
                raise
    finally:
        for number, handler in replaced.items():
            signal.signal(number, handler)
    if process.returncode:
        if failure is not None:
            raise failure(process.returncode, stderr)
        raise EvidenceError(f"{label} exited {process.returncode}: {worker_diagnostic(stderr)}")
    return stdout


def uv_matcher(version: str = VALIDATOR_VERSION, python: str | None = None,
               timeout: float = WORKER_TIMEOUT) -> Matcher:
    """Match through the worker in a separate uv environment."""
    def match(pairs: Sequence[Pair]) -> MatchRun:
        payload = "".join(json.dumps({"id": p.id, "reference": p.reference, "quote": p.quote,
                                      "source": p.source}) + "\n" for p in pairs)
        environment = {key: value for key, value in os.environ.items()
                       if key not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT"}}
        # An empty working directory: nothing the validator might look for
        # in the current directory can come from a checkout.
        with tempfile.TemporaryDirectory(prefix="evidence-replay-") as directory:
            stdout = run_worker(worker_command(version, python), payload, cwd=directory,
                                env=environment, timeout=timeout)
        return parse_worker_output(stdout, pairs, version)
    return match


# A YAML error names its position as "  in "<unicode string>", line N, column M"
# on a line of its own; the offending record line follows, indented further.
_YAML_MARK = re.compile(r'^  in "<unicode string>", line (\d+), column (\d+)', re.MULTILINE)


def unreadable_records(errors: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    """Each record the gate could not read, by path and YAML position only.

    The gate keeps every failure's message, and a YAML message quotes the
    offending line of the record, which can be quote text. Only the path and,
    for a YAML error that names a position, the line and column of its last
    position (where the problem was found) are kept, as integers.
    """
    entries: list[dict[str, Any]] = []
    for error in errors:
        marks = _YAML_MARK.findall(error["error"])
        line, column = (int(marks[-1][0]), int(marks[-1][1])) if marks else (None, None)
        entries.append({"record": error["record"], "line": line, "column": column})
    return entries


def replay(report: Mapping[str, Any], pairs: Sequence[Pair], quote_bearing: Sequence[bool],
           matcher: Matcher) -> dict[str, Any]:
    """Tabulate the matcher's answers against the gate's verdicts."""
    expected = {i for i, row in enumerate(report["results"]) if row["verdict"] in COMPARED}
    if len(pairs) != len(expected) or {pair.id for pair in pairs} != expected:
        raise EvidenceError("replay requires exactly one pair per compared item")
    run = matcher(pairs) if pairs else MatchRun({}, {})
    if set(run.results) != expected:
        raise EvidenceError("matcher did not answer every compared item exactly once")
    rows: list[dict[str, Any]] = []
    agreement: dict[str, Counter[str]] = {verdict: Counter() for verdict in COMPARED}
    reasons: dict[str, Counter[str]] = {verdict: Counter() for verdict in COMPARED}
    not_compared: Counter[str] = Counter()
    for index, row in enumerate(report["results"]):
        verdict = row["verdict"]
        if index in run.results:
            found, reason = run.results[index]
            _check_answer(found, reason)
            replayed = "match" if found else "no_match"
            agreement[verdict][replayed] += 1
            reasons[verdict][reason] += 1
        else:
            replayed, reason = "not_compared", ""
            if quote_bearing[index]:
                not_compared[verdict] += 1
        rows.append({"record": row["record"], "location": row["location"], "gate_verdict": verdict,
                     "reference": row["reference"], "quote_sha256": row["quote_sha256"],
                     "cache_path": row["cache_path"], "cache_sha256": row["cache_sha256"],
                     "known_issue": row.get("known_issue", ""),
                     "quote_bearing": "yes" if quote_bearing[index] else "no",
                     "replay": replayed, "reason": reason})
    return {
        "validator": dict(run.validator),
        "evidence_items": report["evidence_items"],
        "quote_bearing_items": report["quote_bearing_items"],
        "gate_verdicts": dict(report["verdicts"]),
        "gate_ok": {"items": report["verdicts"]["OK"], "match": agreement["OK"]["match"],
                    "no_match": agreement["OK"]["no_match"],
                    "no_match_reasons": dict(sorted((k, v) for k, v in reasons["OK"].items() if k != "match"))},
        "gate_failing": {
            "SNIPPET_NOT_IN_SOURCE": {
                "items": report["verdicts"]["SNIPPET_NOT_IN_SOURCE"],
                "match": agreement["SNIPPET_NOT_IN_SOURCE"]["match"],
                "no_match": agreement["SNIPPET_NOT_IN_SOURCE"]["no_match"],
                "no_match_reasons": dict(sorted((k, v) for k, v in reasons["SNIPPET_NOT_IN_SOURCE"].items()
                                               if k != "match"))},
            # Quote-bearing items the gate made no comparison for, by verdict.
            "not_compared": {v: not_compared[v] for v in VERDICTS if not_compared[v]},
        },
        "unreadable_records": unreadable_records(report["errors"]),
        "rows": rows,
    }


def render(summary: Mapping[str, Any]) -> dict[str, str]:
    """The per-item TSV, the JSON summary and a Markdown table."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=TSV_COLUMNS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(summary["rows"])
    ok, failing = summary["gate_ok"], summary["gate_failing"]
    snippet = failing["SNIPPET_NOT_IN_SOURCE"]
    validator = summary["validator"]
    python = f" on Python {validator['python']}" if validator.get("python") else ""
    lines = [
        f"# Quote gate replay: {summary['mech']}", "",
        f"Repository {summary['repository']} at {summary['revision']}; input: {summary['input_state']}.",
        "Working tree is modified." if summary["working_tree_dirty"] else "Working tree is clean.",
        f"Matcher: {validator.get('validator', VALIDATOR)} {validator.get('version', 'not run')}{python}.",
        f"Evidence items: {summary['evidence_items']}; quote-bearing: {summary['quote_bearing_items']}.",
        "", "## Gate OK items", "",
        "| Gate OK | Validator match | Validator no match |", "|---:|---:|---:|",
        f"| {ok['items']} | {ok['match']} | {ok['no_match']} |",
        "", "## Quote-bearing items with non-OK gate verdicts", "",
        "| Gate verdict | Items | Validator match | Validator no match |", "|---|---:|---:|---:|",
        f"| SNIPPET_NOT_IN_SOURCE | {snippet['items']} | {snippet['match']} | {snippet['no_match']} |",
    ]
    lines.extend(f"| {verdict} | {count} | not compared | |"
                 for verdict, count in failing["not_compared"].items())
    if failing["not_compared"]:
        lines.extend(["", "Not compared: the gate made no comparison for these items, so there is "
                      "nothing to replay."])
    for title, counts in (("OK items the validator does not match", ok["no_match_reasons"]),
                          ("SNIPPET_NOT_IN_SOURCE items it does not match", snippet["no_match_reasons"])):
        if counts:
            lines.extend(["", f"Reasons, {title}: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + "."])
    if summary["unreadable_records"]:
        lines.extend(["", f"Input errors: {len(summary['unreadable_records'])} records could not be "
                      "read; their items are not counted. The JSON summary lists them by path."])
    public = {key: value for key, value in summary.items() if key != "rows"}
    return {"tsv": buffer.getvalue(), "json": json.dumps(public, indent=2, sort_keys=True) + "\n",
            "md": "\n".join(lines) + "\n"}


def main(argv: list[str] | None = None, *, matcher: Matcher | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mech", required=True)
    parser.add_argument("--root", type=Path, required=True,
                        help="exact Mech checkout, with origin identity verified")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--validator-version", default=VALIDATOR_VERSION)
    parser.add_argument("--python", help="interpreter request passed to uv for the worker environment")
    parser.add_argument("--worker-timeout", type=float, default=WORKER_TIMEOUT, metavar="SECONDS",
                        help="stop the worker, environment build included, after this many seconds "
                             f"(default {WORKER_TIMEOUT:g}, at most {WORKER_TIMEOUT_MAX:g})")
    args = parser.parse_args(argv)
    try:
        if not 0 < args.worker_timeout <= WORKER_TIMEOUT_MAX:  # also refuses nan and inf
            raise EvidenceError("--worker-timeout must be more than 0 and at most "
                                f"{WORKER_TIMEOUT_MAX:g} seconds")
        mech = load_fleet_manifest().mechs.get(args.mech)
        if mech is None:
            raise EvidenceError(f"unknown Mech: {args.mech}")
        capability = mech.capability(CAPABILITY)
        if capability is None or not capability.is_enabled:
            raise EvidenceError(f"{args.mech}: evidence validation is not enabled")
        config = EvidenceConfig.from_settings(capability.settings)
        target = RepositoryTarget(mech.key, args.root.expanduser().resolve(), mech.github)
        repo = target.open()
        revision = repo.head.commit.hexsha
        dirty = repo.is_dirty(untracked_files=True)
        opened: set[FileId] = set()
        report, pairs, quote_bearing = collect(target.path, mech.record_globs, config, opened)
        summary = replay(report, pairs, quote_bearing,
                         matcher or uv_matcher(args.validator_version, args.python, args.worker_timeout))
        summary = {"mech": mech.key, "repository": mech.github, "revision": revision,
                   "input_state": "checkout working tree", "working_tree_dirty": dirty, **summary}

        def inputs() -> Iterator[Path]:
            # Include records with no evidence rows and an untracked ledger.
            for pattern in mech.record_globs:
                yield from target.path.glob(pattern)
            if config.known_findings:
                yield target.path / config.known_findings
            for cache in {row["cache_path"] for row in report["results"] if row["cache_path"]}:
                yield target.path / cache

        write_reports(args.output_dir, f"evidence_replay_{mech.key}", render(summary),
                      inputs=inputs(), opened=opened)
    except (EvidenceError, FleetManifestError, RepositoryConfigurationError, OSError, ValueError) as exc:
        print(f"evidence replay: {exc}", file=sys.stderr)
        return 2
    ok, snippet = summary["gate_ok"], summary["gate_failing"]["SNIPPET_NOT_IN_SOURCE"]
    print(f"{mech.key} at {revision}: gate OK {ok['items']} -> validator match {ok['match']}, "
          f"no match {ok['no_match']}; SNIPPET_NOT_IN_SOURCE {snippet['items']} -> validator match "
          f"{snippet['match']}, no match {snippet['no_match']}")
    if summary["unreadable_records"]:
        print(f"  {len(summary['unreadable_records'])} records could not be read", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
