"""Compare quotes with privately held article text listed in a source map.

This runs on its own, outside the quote gate: it leaves every gate verdict and
the gate's exit status untouched, and the gate never reads what it writes. The
gate's own `validate_corpus` picks the evidence items from the Mech's manifest
profile and supplies each one's current verdict. Every item that carries a
quote and cites a reference the map lists (`kg_microbe_evidence.source_map`)
is then handed, with the mapped file, to linkml-reference-validator 0.10.0
running in the replay harness's isolated environment
(`source_check_worker.py`), which reads the file and matches the quote with
its own code, settings and reason codes. Items citing a reference the map
lacks are skipped and tallied on their own line.

The worker receives paths, hashes and quotes, and returns only verdicts,
reason codes, hashes and character counts; nothing here writes or prints any
of the article text. Reports go to `--output-dir`, which may lie in neither
the Mech checkout nor the claw checkout.

Exit status is 0 for any counts, and 2 when the counts cannot be trusted: a
map or output directory that is refused, records that cannot be read (listed
by path, never by message, as in the replay), a quote whose hash no longer
equals the gate's, a worker failure, or a worker still running after
`--worker-timeout` seconds.

    uv run python -m kg_microbe_evidence.source_check --mech habitatmech \\
        --root /path/to/HabitatMech --source-map /elsewhere/source-map.json \\
        --output-dir /elsewhere/out
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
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
    validate_corpus,
)
from kg_microbe_evidence.replay import (
    VALIDATOR,
    VALIDATOR_VERSION,
    WORKER_TIMEOUT,
    first_quote,
    run_worker,
    unreadable_records,
    worker_command,
)
from kg_microbe_evidence.source_map import SourceMap, load_source_map, refuse_inside
from kg_microbe_fleet import FleetManifestError, UniqueKeySafeLoader, load_fleet_manifest
from kg_microbe_fleet.roots import claw_root
from plugins.repository_settings import RepositoryConfigurationError, RepositoryTarget

WORKER = Path(__file__).with_name("source_check_worker.py")
STATUSES = ("match", "no_match", "not_compared")
TSV_COLUMNS = ("record", "location", "reference", "quote_sha256", "gate_verdict", "private_verdict",
               "reason", "source_sha256", "validator_version")


@dataclass(frozen=True)
class Job:
    """One quote and the mapped file it is compared with."""

    id: int
    reference: str
    quote: str
    path: str
    sha256: str
    media_type: str


@dataclass(frozen=True)
class SourceRun:
    """What the matcher answered: (status, reason) per job, and text length per file."""

    validator: Mapping[str, Any]
    results: Mapping[int, tuple[str, str]]
    characters: Mapping[str, int]


Matcher = Callable[[Sequence[Job]], SourceRun]


def collect(root: Path, globs: Sequence[str], config: EvidenceConfig,
            source_map: SourceMap) -> tuple[dict[str, Any], list[Job], list[str]]:
    """Run the gate, then pair each quoted item that cites a mapped reference with its file.

    Returns the gate's report, the jobs (each id is the row's index in
    `report["results"]`), and each row's scope: `no_quote`,
    `not_in_source_map` or `compared`. A recovered quote must hash as the
    gate recorded; any difference raises.
    """
    root = root.resolve()
    report = validate_corpus(root, globs, config)
    items: dict[str, dict[str, object]] = {}
    for record in sorted({row["record"] for row in report["results"]}):
        document = yaml.load((root / record).read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader)
        items[record] = {location: item for location, item in iter_evidence(document, config.evidence_fields)
                         if config.selects(location)}
    jobs: list[Job] = []
    scope: list[str] = []
    for index, row in enumerate(report["results"]):
        where = f"{row['record']} {row['location']}"
        if row["location"] not in items[row["record"]]:
            raise EvidenceError(f"{where}: evidence item changed after the gate read it")
        item = items[row["record"]][row["location"]]
        if not bears_quote(item, config):
            scope.append("no_quote")
            continue
        entry = source_map.entries.get(row["reference"])
        if entry is None:
            scope.append("not_in_source_map")
            continue
        assert isinstance(item, Mapping)  # a quote-bearing item is an object
        quote = first_quote(item, config)
        if hashlib.sha256(quote.encode()).hexdigest() != row["quote_sha256"]:
            raise EvidenceError(f"{where}: quote does not hash as the gate recorded")
        jobs.append(Job(index, row["reference"], quote, str(entry.path), entry.sha256, entry.media_type))
        scope.append("compared")
    return report, jobs, scope


def parse_worker_output(text: str, jobs: Sequence[Job], version: str) -> SourceRun:
    """Read the worker's answer; every job must be answered exactly once, for its own file."""
    lines = [json.loads(line) for line in text.splitlines() if line.strip()]
    if not lines or lines[0].get("validator") != VALIDATOR or lines[0].get("version") != version:
        raise EvidenceError(f"source check worker did not report {VALIDATOR} {version}")
    distributions = lines[0].get("distributions")
    if (not isinstance(lines[0].get("python"), str) or not isinstance(distributions, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in distributions.items())):
        raise EvidenceError("source check worker did not report its Python version and distributions")
    expected = {job.id: job.sha256 for job in jobs}
    results: dict[int, tuple[str, str]] = {}
    characters: dict[str, int] = {}
    for row in lines[1:]:
        identifier, status, reason = row.get("id"), row.get("status"), row.get("reason")
        if (not isinstance(identifier, int) or identifier in results or status not in STATUSES or not isinstance(reason, str)
                or identifier not in expected or row.get("sha256") != expected[identifier]
                or not isinstance(row.get("characters"), int)):
            raise EvidenceError("source check worker returned a malformed or repeated answer")
        results[identifier] = (status, reason)
        characters[row["sha256"]] = row["characters"]
    if set(results) != set(expected):
        raise EvidenceError("source check worker did not answer every job exactly once")
    return SourceRun(lines[0], results, characters)


def uv_matcher(version: str = VALIDATOR_VERSION, python: str | None = None,
               timeout: float = WORKER_TIMEOUT) -> Matcher:
    """Compare through the worker in the replay harness's separate uv environment.

    `run_worker` gives the worker a process group of its own and kills the
    group after `timeout` seconds or on an interrupt.
    """
    def match(jobs: Sequence[Job]) -> SourceRun:
        payload = "".join(json.dumps(job.__dict__) + "\n" for job in jobs)
        environment = {key: value for key, value in os.environ.items()
                       if key not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT"}}
        with tempfile.TemporaryDirectory(prefix="evidence-source-check-") as directory:
            stdout = run_worker(worker_command(version, python, WORKER), payload, cwd=directory,
                                env=environment, timeout=timeout, label="source check worker")
        return parse_worker_output(stdout, jobs, version)
    return match


def check(report: Mapping[str, Any], jobs: Sequence[Job], scope: Sequence[str], source_map: SourceMap,
          matcher: Matcher) -> dict[str, Any]:
    """Count each class on its own, so an unchecked item cannot pass for a checked one."""
    run = matcher(jobs) if jobs else SourceRun({}, {}, {})
    if set(run.results) != {job.id for job in jobs}:
        raise EvidenceError("matcher did not answer every compared item exactly once")
    version = str(run.validator.get("version", ""))
    by_id = {job.id: job for job in jobs}
    classes: Counter[str] = Counter()
    by_verdict: dict[str, Counter[str]] = {verdict: Counter() for verdict in VERDICTS}
    reasons: dict[str, Counter[str]] = {"no_match": Counter(), "not_compared": Counter()}
    per_source: Counter[str] = Counter()
    rows: list[dict[str, str]] = []
    for index, row in enumerate(report["results"]):
        classes[scope[index]] += 1
        if scope[index] != "compared":
            continue
        job = by_id[index]
        status, reason = run.results[index]
        classes[status] += 1
        by_verdict[row["verdict"]][status] += 1
        if status in reasons:
            reasons[status][reason] += 1
        per_source[job.reference] += 1
        rows.append({"record": row["record"], "location": row["location"], "reference": job.reference,
                     "quote_sha256": row["quote_sha256"], "gate_verdict": row["verdict"],
                     "private_verdict": status, "reason": reason, "source_sha256": job.sha256,
                     "validator_version": version})
    compared = {status: classes[status] for status in STATUSES}
    quote_bearing = classes["not_in_source_map"] + classes["compared"]
    if classes["compared"] != sum(compared.values()) or len(scope) != classes["no_quote"] + quote_bearing:
        raise EvidenceError("item classes do not add up")
    entries = source_map.entries
    return {
        "validator": dict(run.validator),
        "source_map": {
            "entries": source_map.entry_count,
            "references": len(entries),
            "references_cited_by_a_quote_bearing_item": len(per_source),
            "references_cited_by_no_quote_bearing_item": sorted(set(entries) - set(per_source)),
            "unread_keys": list(source_map.unread_keys),
        },
        "sources": [{"reference": reference, "sha256": entries[reference].sha256,
                     "media_type": entries[reference].media_type, "kind": entries[reference].kind,
                     "items": per_source[reference],
                     "characters": run.characters.get(entries[reference].sha256)}
                    for reference in sorted(per_source)],
        "evidence_items": len(scope),
        "items": {"without_quote": classes["no_quote"], "quote_bearing": quote_bearing,
                  "reference_not_in_source_map": classes["not_in_source_map"],
                  "compared": compared},
        "no_match_reasons": dict(sorted(reasons["no_match"].items())),
        "not_compared_reasons": dict(sorted(reasons["not_compared"].items())),
        "by_gate_verdict": {verdict: {status: by_verdict[verdict][status] for status in STATUSES}
                            for verdict in VERDICTS},
        "unreadable_records": unreadable_records(report["errors"]),
        "rows": rows,
    }


def render(summary: Mapping[str, Any]) -> dict[str, str]:
    """The per-item TSV, the JSON summary and a Markdown table with a line for every class."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=TSV_COLUMNS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(summary["rows"])
    items, compared, mapped = summary["items"], summary["items"]["compared"], summary["source_map"]
    validator = summary["validator"]
    lines = [
        f"# Quotes compared with privately held text: {summary['mech']}", "",
        f"Repository {summary['repository']} at {summary['revision']}; matcher "
        f"{validator.get('validator', VALIDATOR)} {validator.get('version', 'not run')}, default configuration.",
        f"Source map: {mapped['entries']} entries for {mapped['references']} references; "
        f"{mapped['references_cited_by_a_quote_bearing_item']} cited by a quote-bearing item, "
        f"{len(mapped['references_cited_by_no_quote_bearing_item'])} by none.",
        "", "| Items | Count |", "|---|---:|",
        f"| Evidence items in the gate's scope | {summary['evidence_items']} |",
        f"| Without a quote: nothing to compare | {items['without_quote']} |",
        f"| Quote-bearing | {items['quote_bearing']} |",
        f"| Reference not in the source map: left out, unverified | {items['reference_not_in_source_map']} |",
        f"| Compared: match | {compared['match']} |",
        f"| Compared: no match | {compared['no_match']} |",
        f"| Not compared: unverified | {compared['not_compared']} |",
        "", "## By current gate verdict", "",
        "| Gate verdict | Match | No match | Not compared |", "|---|---:|---:|---:|",
    ]
    lines.extend(f"| {verdict} | {counts['match']} | {counts['no_match']} | {counts['not_compared']} |"
                 for verdict, counts in summary["by_gate_verdict"].items())
    for title, counts in (("no match", summary["no_match_reasons"]),
                          ("not compared", summary["not_compared_reasons"])):
        if counts:
            lines.extend(["", f"Reasons, {title}: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + "."])
    calls = validator.get("calls") or {}
    if calls:
        lines.extend(["", "Text read by format: " + "; ".join(f"{k}: {v}" for k, v in calls.items()) + ".",
                      "The XML extractor reads a JATS article's body and tables, not its title or "
                      "abstract, so no match against XML means not in the body or tables."])
    if mapped["unread_keys"]:
        lines.extend(["", "Source map keys not read: " + ", ".join(mapped["unread_keys"]) + "."])
    if summary["unreadable_records"]:
        lines.extend(["", f"Input errors: {len(summary['unreadable_records'])} records could not be "
                      "read; their items are not counted. The JSON summary lists them by path."])
    public = {key: value for key, value in summary.items() if key != "rows"}
    return {"tsv": buffer.getvalue(), "json": json.dumps(public, indent=2, sort_keys=True) + "\n",
            "md": "\n".join(lines) + "\n"}


def write_outputs(rendered: Mapping[str, str], output: Path, mech: str) -> None:
    """Replace each output file atomically; a symlinked target is refused."""
    output.mkdir(parents=True, exist_ok=True)
    for suffix, text in rendered.items():
        target = output / f"evidence_source_check_{mech}.{suffix}"
        if target.is_symlink():
            raise EvidenceError("an output file must not be a symlink")
        descriptor, name = tempfile.mkstemp(dir=output)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(text)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None, *, matcher: Matcher | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mech", required=True)
    parser.add_argument("--root", type=Path, required=True,
                        help="exact Mech checkout, with origin identity verified")
    parser.add_argument("--source-map", type=Path, required=True,
                        help="source map JSON, outside every checkout")
    parser.add_argument("--output-dir", type=Path, required=True,
                        help="report directory outside the Mech and claw checkouts")
    parser.add_argument("--validator-version", default=VALIDATOR_VERSION)
    parser.add_argument("--python", help="interpreter request passed to uv for the worker environment")
    parser.add_argument("--worker-timeout", type=float, default=WORKER_TIMEOUT, metavar="SECONDS",
                        help="stop the worker, environment build included, after this many seconds "
                             f"(default {WORKER_TIMEOUT:g})")
    args = parser.parse_args(argv)
    try:
        if not args.worker_timeout > 0:
            raise EvidenceError("--worker-timeout must be a positive number of seconds")
        mech = load_fleet_manifest().mechs.get(args.mech)
        if mech is None:
            raise EvidenceError(f"unknown Mech: {args.mech}")
        capability = mech.capability(CAPABILITY)
        if capability is None or not capability.is_enabled:
            raise EvidenceError(f"{args.mech}: evidence validation is not enabled, so the gate selects nothing")
        config = EvidenceConfig.from_settings(capability.settings)
        target = RepositoryTarget(mech.key, args.root.expanduser().resolve(), mech.github)
        revision = target.open().head.commit.hexsha
        roots = {"Mech checkout": target.path, "claw checkout": claw_root()}
        output = args.output_dir.expanduser().absolute()
        refuse_inside(output, roots, "output directory")
        map_path = args.source_map.expanduser().absolute()
        refuse_inside(map_path, roots, "source map")
        source_map = load_source_map(map_path, roots)
        report, jobs, scope = collect(target.path, mech.record_globs, config, source_map)
        summary = check(report, jobs, scope, source_map,
                        matcher or uv_matcher(args.validator_version, args.python, args.worker_timeout))
        summary = {"mech": mech.key, "repository": mech.github, "revision": revision,
                   "input_state": "checkout working tree", **summary}
        write_outputs(render(summary), output, mech.key)
    except (EvidenceError, FleetManifestError, RepositoryConfigurationError, OSError, ValueError) as exc:
        print(f"evidence source check: {exc}", file=sys.stderr)
        return 2
    items, compared = summary["items"], summary["items"]["compared"]
    print(f"{mech.key} at {revision}: {items['quote_bearing']} quote-bearing items; "
          f"{items['reference_not_in_source_map']} not in the source map; compared: match {compared['match']}, "
          f"no match {compared['no_match']}, not compared {compared['not_compared']}")
    if summary["unreadable_records"]:
        print(f"  {len(summary['unreadable_records'])} records could not be read", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
