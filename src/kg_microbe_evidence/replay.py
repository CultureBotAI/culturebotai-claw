"""Replay the quote gate's comparisons through linkml-reference-validator's matcher.

A read-only measurement for moving the comparison to the validator later. The
gate still selects every evidence item and decides every verdict, exactly as
`validate_corpus` does. For each item where the gate compared a quote with a
cached abstract (verdict OK or SNIPPET_NOT_IN_SOURCE), the raw quote and the
raw abstract body go to the validator's matcher, which runs in its own
isolated uv environment (`replay_worker.py`), so claw's own dependency pin is
neither used nor changed. Nothing is normalized here first: what the
validator would decide is what gets counted.

Pairs travel over the worker's stdin and stdout, so no quote or abstract text
is written to disk, and the validator never reads a cache of its own. The
outputs carry hashes, verdicts and reason codes only.

A disagreement is a finding, not a failure: the command exits 0 whatever the
counts are, and 2 when it cannot vouch for them (unreadable records, a quote or
cache that no longer matches the gate's hash, a worker failure).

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
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from kg_microbe_evidence import (
    CAPABILITY,
    VERDICTS,
    EvidenceConfig,
    EvidenceError,
    bears_quote,
    iter_evidence,
    normalize,
    parse_cache_text,
    validate_corpus,
)
from kg_microbe_fleet import FleetManifestError, UniqueKeySafeLoader, load_fleet_manifest
from plugins.repository_settings import RepositoryConfigurationError, RepositoryTarget

VALIDATOR = "linkml-reference-validator"
VALIDATOR_VERSION = "0.10.0"
WORKER = Path(__file__).with_name("replay_worker.py")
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


def collect(root: Path, globs: Sequence[str], config: EvidenceConfig) -> tuple[dict[str, Any], list[Pair], list[bool]]:
    """Run the gate, then recover the quote and abstract of every compared item.

    Returns the gate's own report, one pair per compared row (its id is the
    row's index in `report["results"]`), and whether each row is quote-bearing.
    Every recovered pair is checked against the gate's row: the quote and the
    cache must hash as the gate recorded, and the gate's comparison of the
    recovered pair must give the gate's verdict. Any difference raises.
    """
    root = root.resolve()
    report = validate_corpus(root, globs, config)
    items: dict[str, dict[str, object]] = {}
    for record in sorted({row["record"] for row in report["results"]}):
        document = yaml.load((root / record).read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader)
        items[record] = {location: item for location, item in iter_evidence(document, config.evidence_fields)
                         if config.selects(location)}
    pairs: list[Pair] = []
    quote_bearing: list[bool] = []
    for index, row in enumerate(report["results"]):
        if row["location"] not in items[row["record"]]:
            raise EvidenceError(f"{row['record']} {row['location']}: evidence item changed after the gate read it")
        item = items[row["record"]][row["location"]]
        quote_bearing.append(bears_quote(item, config))
        if row["verdict"] not in COMPARED:
            continue
        assert isinstance(item, Mapping)  # a compared item is an object
        where = f"{row['record']} {row['location']}"
        quote = first_quote(item, config)
        if _sha256(quote.encode()) != row["quote_sha256"]:
            raise EvidenceError(f"{where}: quote does not hash as the gate recorded")
        raw = (root / row["cache_path"]).read_bytes()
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


def parse_worker_output(text: str, pairs: Sequence[Pair], version: str) -> MatchRun:
    """Read the worker's answer; every pair must be answered exactly once."""
    lines = [json.loads(line) for line in text.splitlines() if line.strip()]
    if not lines or lines[0].get("validator") != VALIDATOR or lines[0].get("version") != version:
        raise EvidenceError(f"replay worker did not report {VALIDATOR} {version}")
    results: dict[int, tuple[bool, str]] = {}
    for row in lines[1:]:
        found, reason = row.get("found"), row.get("reason")
        if row.get("id") in results or not isinstance(found, bool) or not isinstance(reason, str):
            raise EvidenceError("replay worker returned a malformed or repeated answer")
        results[row["id"]] = (found, reason)
    if set(results) != {pair.id for pair in pairs}:
        raise EvidenceError("replay worker did not answer every pair exactly once")
    return MatchRun(lines[0], results)


def uv_matcher(version: str = VALIDATOR_VERSION, python: str | None = None) -> Matcher:
    """Match through the worker in an isolated uv environment."""
    def match(pairs: Sequence[Pair]) -> MatchRun:
        payload = "".join(json.dumps({"id": p.id, "reference": p.reference, "quote": p.quote,
                                      "source": p.source}) + "\n" for p in pairs)
        environment = {key: value for key, value in os.environ.items()
                       if key not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT"}}
        # An empty working directory: nothing the validator might look for
        # in the current directory can come from a checkout.
        with tempfile.TemporaryDirectory(prefix="evidence-replay-") as directory:
            completed = subprocess.run(worker_command(version, python), input=payload, text=True,
                                       capture_output=True, check=False, cwd=directory, env=environment)
        if completed.returncode:
            tail = completed.stderr.strip().splitlines()[-1:] or ["no diagnostic"]
            raise EvidenceError(f"replay worker exited {completed.returncode}: {tail[0]}")
        return parse_worker_output(completed.stdout, pairs, version)
    return match


def replay(report: Mapping[str, Any], pairs: Sequence[Pair], quote_bearing: Sequence[bool],
           matcher: Matcher) -> dict[str, Any]:
    """Tabulate the matcher's answers against the gate's verdicts."""
    run = matcher(pairs) if pairs else MatchRun({}, {})
    if set(run.results) != {pair.id for pair in pairs}:
        raise EvidenceError("matcher did not answer every compared item exactly once")
    rows: list[dict[str, Any]] = []
    agreement: dict[str, Counter[str]] = {verdict: Counter() for verdict in COMPARED}
    reasons: dict[str, Counter[str]] = {verdict: Counter() for verdict in COMPARED}
    not_compared: Counter[str] = Counter()
    for index, row in enumerate(report["results"]):
        verdict = row["verdict"]
        if index in run.results:
            found, reason = run.results[index]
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
            "not_compared_no_source_text": {v: not_compared[v] for v in VERDICTS if not_compared[v]},
        },
        "errors": list(report["errors"]),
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
    lines = [
        f"# Quote gate replay: {summary['mech']}", "",
        f"Repository {summary['repository']} at {summary['revision']}; "
        f"matcher {validator.get('validator', VALIDATOR)} {validator.get('version', 'not run')}.",
        f"Evidence items: {summary['evidence_items']}; quote-bearing: {summary['quote_bearing_items']}.",
        "", "## Gate OK items", "",
        "| Gate OK | Validator match | Validator no match |", "|---:|---:|---:|",
        f"| {ok['items']} | {ok['match']} | {ok['no_match']} |",
        "", "## Gate failing quote-bearing items", "",
        "| Gate verdict | Items | Validator match | Validator no match |", "|---|---:|---:|---:|",
        f"| SNIPPET_NOT_IN_SOURCE | {snippet['items']} | {snippet['match']} | {snippet['no_match']} |",
    ]
    lines.extend(f"| {verdict} | {count} | not compared: no source text | |"
                 for verdict, count in failing["not_compared_no_source_text"].items())
    for title, counts in (("OK items the validator does not match", ok["no_match_reasons"]),
                          ("SNIPPET_NOT_IN_SOURCE items it does not match", snippet["no_match_reasons"])):
        if counts:
            lines.extend(["", f"Reasons, {title}: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + "."])
    if summary["errors"]:
        lines.extend(["", f"Input errors: {len(summary['errors'])} records could not be read; "
                      "their items are not counted."])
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
    args = parser.parse_args(argv)
    try:
        mech = load_fleet_manifest().mechs.get(args.mech)
        if mech is None:
            raise EvidenceError(f"unknown Mech: {args.mech}")
        capability = mech.capability(CAPABILITY)
        if capability is None or not capability.is_enabled:
            raise EvidenceError(f"{args.mech}: evidence validation is not enabled")
        config = EvidenceConfig.from_settings(capability.settings)
        target = RepositoryTarget(mech.key, args.root.expanduser().resolve(), mech.github)
        revision = target.open().head.commit.hexsha
        report, pairs, quote_bearing = collect(target.path, mech.record_globs, config)
        summary = replay(report, pairs, quote_bearing,
                         matcher or uv_matcher(args.validator_version, args.python))
        summary = {"mech": mech.key, "repository": mech.github, "revision": revision,
                   "input_state": "checkout working tree", **summary}
        output = args.output_dir.expanduser().resolve()
        output.mkdir(parents=True, exist_ok=True)
        for suffix, text in render(summary).items():
            (output / f"evidence_replay_{mech.key}.{suffix}").write_text(text, encoding="utf-8")
    except (EvidenceError, FleetManifestError, RepositoryConfigurationError, OSError, ValueError) as exc:
        print(f"evidence replay: {exc}", file=sys.stderr)
        return 2
    ok, snippet = summary["gate_ok"], summary["gate_failing"]["SNIPPET_NOT_IN_SOURCE"]
    print(f"{mech.key} at {revision}: gate OK {ok['items']} -> validator match {ok['match']}, "
          f"no match {ok['no_match']}; SNIPPET_NOT_IN_SOURCE {snippet['items']} -> validator match "
          f"{snippet['match']}, no match {snippet['no_match']}")
    if summary["errors"]:
        print(f"  {len(summary['errors'])} records could not be read", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
