"""Compare quotes with privately held article text listed in a source map.

This runs on its own, outside the quote gate: it leaves every gate verdict and
the gate's exit status untouched, and the gate never reads what it writes. The
gate's own `validate_corpus` picks the evidence items from the Mech's manifest
profile and supplies each one's current verdict and reference. A quote-bearing
item is attempted when any reference it cites is in the map
(`kg_microbe_evidence.source_map`): of the cited references the map lists,
a PMID is used before a DOI, the gate's own precedence, and two mapped DOIs
with no mapped PMID conflict, as they would for the gate, so that item is not
compared. The quote and the mapped file then go to
linkml-reference-validator 0.10.0 running in the replay harness's isolated
environment (`source_check_worker.py`), which reads the file and matches the
quote with its own code, settings and reason codes. An item whose gate
reference is empty (the gate found no citation it could use) and an item
citing nothing the map lists are left out, each class counted on its own line.

The worker receives paths, hashes and quotes, and returns only verdicts,
reason codes, hashes and character counts, and the only line of its stderr
ever shown is one it wrote itself; nothing here writes or prints any of the
article text. Reports go to `--output-dir`, which, like the map and every
file it lists, may lie neither in the Mech checkout or the claw checkout nor
in any other git checkout.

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
from dataclasses import field as dataclass_field
from pathlib import Path
from typing import Any, NoReturn

import yaml

from kg_microbe_evidence import (
    _PMID,
    CAPABILITY,
    VERDICTS,
    EvidenceConfig,
    EvidenceError,
    FileId,
    bears_quote,
    iter_evidence,
    normalize_doi,
    read_input_text,
    validate_corpus,
)
from kg_microbe_evidence.replay import (
    VALIDATOR,
    VALIDATOR_VERSION,
    WORKER_TIMEOUT,
    WORKER_TIMEOUT_MAX,
    first_quote,
    run_worker,
    unreadable_records,
    worker_command,
)
from kg_microbe_evidence.reports import write_reports
from kg_microbe_evidence.source_check_worker import PREFIX, REASONS, public_header, safe_refusal
from kg_microbe_evidence.source_map import SourceMap, SourceMapError, load_source_map, refuse_inside
from kg_microbe_fleet import UniqueKeySafeLoader, load_fleet_manifest
from kg_microbe_fleet.roots import claw_root
from plugins.repository_settings import RepositoryTarget

WORKER = Path(__file__).with_name("source_check_worker.py")
STATUSES = ("match", "no_match", "not_compared")
MEDIA_TYPES = {"application/xml", "text/xml", "text/html", "application/pdf",
               "text/plain", "text/markdown", "application/epub+zip"}
SUMMARY_FIELDS = (
    "mech", "repository", "revision", "input_state", "validator", "source_map", "sources",
    "text_coverage", "evidence_items", "items", "no_match_reasons", "not_compared_reasons",
    "by_gate_verdict", "unreadable_records",
)
# Each evidence item's class; only `attempted` items have a private verdict.
SCOPES = ("no_quote", "no_gate_reference", "not_in_source_map", "attempted")
TSV_COLUMNS = ("record", "location", "gate_reference", "source_reference", "quote_sha256", "gate_verdict",
               "private_verdict", "reason", "source_sha256", "source_characters", "validator_version")
# What the text of each format holds when read with linkml-reference-validator 0.10.0.
TEXT_COVERAGE = {
    "xml": "the JATS body and tables, not the title, abstract or other front matter",
    "html": "the publisher's article-body container if the page has one, else the whole article or main "
            "element, kept only when it has a research section (introduction, methods, results, discussion "
            "and the like) or is a body container of two or more paragraphs; navigation, header, footer, aside, "
            "abstract and bibliography are removed, but other blocks inside that region, such as a cited-by "
            "box, stay; a page with no such region gives no text and is not compared",
    "pdf": "all text drawn on every page, running heads, footers and stamps included",
    "text": "the whole file decoded as UTF-8, markup included (text/plain and text/markdown)",
}


@dataclass(frozen=True)
class Job:
    """One quote and the mapped file it is compared with."""

    id: int
    reference: str
    quote: str
    path: str
    sha256: str
    media_type: str
    identity: FileId | None = dataclass_field(default=None, repr=False)


@dataclass(frozen=True)
class SourceRun:
    """What the matcher answered: (status, reason) and characters of text read, per job."""

    validator: Mapping[str, Any]
    results: Mapping[int, tuple[str, str]]
    characters: Mapping[int, int]


Matcher = Callable[[Sequence[Job]], SourceRun]


@dataclass(frozen=True)
class Selection:
    """The gate's report and, per row, what the source check makes of it.

    `scope` holds each row's class (`SCOPES`). An attempted row either has a
    job (its id is the row's index in `report["results"]`) or is in
    `decided`, not compared for a reason known before matching. `cited` is
    every reference some quote-bearing item cites.
    """

    report: dict[str, Any]
    jobs: list[Job]
    scope: list[str]
    decided: dict[int, tuple[str, str]]
    cited: frozenset[str]


def cited_references(item: Mapping[str, Any], config: EvidenceConfig) -> list[str]:
    """Every PMID and DOI an item cites, PMIDs first, each in the gate's spelling.

    Read as `EvidenceValidator.check_item` reads the reference fields: a value
    is a PMID in the `pmid` slot, or as `PMID:<n>` in any slot but `doi`;
    any other value counts when it names a DOI. A value that is not text, or a
    `pmid` slot naming no PMID, cites nothing here; the gate calls that item
    invalid.
    """
    pmids: list[str] = []
    dois: list[str] = []
    for field in config.reference_fields:
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            continue
        text = value.strip()
        match = _PMID.fullmatch(text)
        if field == "pmid" and match is None:
            continue
        if field != "doi" and match and (field == "pmid" or text.upper().startswith("PMID:")):
            pmids.append(f"PMID:{match.group(1)}")
            continue
        doi = normalize_doi(text)
        if doi is not None:
            dois.append(f"DOI:{doi}")
    return list(dict.fromkeys([*pmids, *dois]))


def collect(root: Path, globs: Sequence[str], config: EvidenceConfig, source_map: SourceMap,
            opened: set[FileId] | None = None) -> Selection:
    """Run the gate, then pair each quote-bearing item that cites a mapped reference with its file.

    A recovered quote must hash as the gate recorded, and where the gate's
    reference is in the map it must be the one chosen here; any difference
    raises.
    """
    root = root.resolve()
    report = validate_corpus(root, globs, config, opened=opened)
    items: dict[str, dict[str, object]] = {}
    for record in sorted({row["record"] for row in report["results"]}):
        document = yaml.load(read_input_text(root / record, opened), Loader=UniqueKeySafeLoader)
        items[record] = {location: item for location, item in iter_evidence(document, config.evidence_fields)
                         if config.selects(location)}
    entries = source_map.entries
    jobs: list[Job] = []
    scope: list[str] = []
    decided: dict[int, tuple[str, str]] = {}
    cited: set[str] = set()
    for index, row in enumerate(report["results"]):
        where = f"{row['record']} {row['location']}"
        if row["location"] not in items[row["record"]]:
            raise EvidenceError(f"{where}: evidence item changed after the gate read it")
        item = items[row["record"]][row["location"]]
        if not bears_quote(item, config):
            scope.append("no_quote")
            continue
        assert isinstance(item, Mapping)  # a quote-bearing item is an object
        references = cited_references(item, config)
        cited.update(references)
        if not row["reference"]:
            scope.append("no_gate_reference")
            continue
        mapped = [reference for reference in references if reference in entries]
        candidates = [reference for reference in mapped if reference.startswith("PMID:")] or mapped
        # An unsupported reference is the raw value the gate could not read as
        # a PMID or a DOI (`PMID:12` in a `doi` slot, say), not a citation.
        if (row["verdict"] != "UNSUPPORTED_REFERENCE" and row["reference"] in entries
                and candidates != [row["reference"]]):
            raise EvidenceError(f"{where}: the references read here do not give the gate's reference")
        if not candidates:
            scope.append("not_in_source_map")
            continue
        quote = first_quote(item, config)
        if hashlib.sha256(quote.encode()).hexdigest() != row["quote_sha256"]:
            raise EvidenceError(f"{where}: quote does not hash as the gate recorded")
        scope.append("attempted")
        if len(candidates) > 1:
            decided[index] = ("not_compared", "conflicting_references")
            continue
        entry = entries[candidates[0]]
        jobs.append(Job(index, entry.reference, quote, str(entry.path), entry.sha256,
                        entry.media_type, entry.identity))
    return Selection(report, jobs, scope, decided, frozenset(cited))


def parse_worker_output(text: str, jobs: Sequence[Job], version: str) -> SourceRun:
    """Read the worker's answer; every job must be answered exactly once, for its own file."""
    lines = [json.loads(line) for line in text.splitlines() if line.strip()]
    if not lines or lines[0].get("validator") != VALIDATOR or lines[0].get("version") != version:
        raise EvidenceError("source check worker did not report the requested validator version")
    distributions = lines[0].get("distributions")
    if (not isinstance(lines[0].get("python"), str) or not isinstance(distributions, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in distributions.items())):
        raise EvidenceError("source check worker did not report its Python version and distributions")
    expected = {job.id: job.sha256 for job in jobs}
    results: dict[int, tuple[str, str]] = {}
    characters: dict[int, int] = {}
    for row in lines[1:]:
        identifier, status, reason = row.get("id"), row.get("status"), row.get("reason")
        if (type(identifier) is not int or identifier in results or status not in STATUSES
                or not isinstance(reason, str) or reason not in REASONS[status]
                or identifier not in expected or row.get("sha256") != expected[identifier]
                or type(row.get("characters")) is not int or row["characters"] < 0):
            raise EvidenceError("source check worker returned a malformed or repeated answer")
        results[identifier] = (status, reason)
        characters[identifier] = row["characters"]
    if set(results) != set(expected):
        raise EvidenceError("source check worker did not answer every job exactly once")
    return SourceRun(public_header(lines[0]), results, characters)


_TIMEOUT = f"--worker-timeout must be more than 0 and at most {WORKER_TIMEOUT_MAX:g} seconds"
_UNKNOWN = "unknown Mech"
_DISABLED = "evidence validation is not enabled, so the gate selects nothing"
_WITHHELD = "check failed, details withheld"
_UV_HINT = "Check that uv is installed and its cache has the requested validator for offline use."


class _PublicError(EvidenceError):
    """Construct diagnostics from fixed messages or validated worker fields."""

    def __init__(self, message: str = "", *, worker_exit: int | None = None, refusal: str = "") -> None:
        if type(worker_exit) is int:
            detail = (PREFIX + refusal if safe_refusal(refusal)
                      else "no message of its own on stderr. Other output is withheld. " + _UV_HINT)
            super().__init__(f"source check worker exited {worker_exit}: {detail}")
        else:
            super().__init__(message if type(message) is str and message in (_TIMEOUT, _UNKNOWN, _DISABLED, _UV_HINT)
                             else _WITHHELD)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "evidence source check: invalid arguments (see --help)\n")


def _worker_failure(code: int, stderr: str) -> EvidenceError:
    for line in reversed(stderr.splitlines()):
        if line.startswith(PREFIX) and safe_refusal(line[len(PREFIX):]):
            return _PublicError(worker_exit=code, refusal=line[len(PREFIX):])
    return _PublicError(worker_exit=code)


def uv_matcher(version: str = VALIDATOR_VERSION, python: str | None = None,
               timeout: float = WORKER_TIMEOUT) -> Matcher:
    """Compare through the worker in the replay harness's separate uv environment.

    `run_worker` gives the worker a process group of its own and kills the
    group after `timeout` seconds or on an interrupt. If the worker fails, only
    a recognized refusal with the worker prefix is shown: the worker writes
    nothing else there, and anything else (uv's output, or a library's, which
    can quote the file read) is withheld.
    """
    def match(jobs: Sequence[Job]) -> SourceRun:
        payload = "".join(json.dumps(job.__dict__) + "\n" for job in jobs)
        environment = {key: value for key, value in os.environ.items()
                       if key not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT"}}
        with tempfile.TemporaryDirectory(prefix="evidence-source-check-") as directory:
            try:
                stdout = run_worker(worker_command(version, python, WORKER), payload, cwd=directory,
                                    env=environment, timeout=timeout, label="source check worker",
                                    failure=_worker_failure)
            except FileNotFoundError:
                raise _PublicError(_UV_HINT) from None
        return parse_worker_output(stdout, jobs, version)
    return match


def check(selection: Selection, source_map: SourceMap, matcher: Matcher) -> dict[str, Any]:
    """Count each class on its own, so an unchecked item cannot pass for a checked one."""
    report, jobs, scope = selection.report, selection.jobs, selection.scope
    run = matcher(jobs) if jobs else SourceRun({}, {}, {})
    if set(run.results) != {job.id for job in jobs}:
        raise EvidenceError("matcher did not answer every compared item exactly once")
    results = {**run.results, **selection.decided}
    # Injected matchers must obey the same output policy as the subprocess.
    for identifier, (status, reason) in run.results.items():
        count = run.characters.get(identifier)
        if (status not in STATUSES or reason not in REASONS[status]
                or (count is not None and (type(count) is not int or count < 0))):
            raise EvidenceError("source check returned an invalid outcome")
    validator = public_header(dict(run.validator))
    version = validator.get("version", "")
    by_id = {job.id: job for job in jobs}
    classes: Counter[str] = Counter()
    by_verdict: dict[str, Counter[str]] = {verdict: Counter() for verdict in VERDICTS}
    reasons: dict[str, Counter[str]] = {"no_match": Counter(), "not_compared": Counter()}
    per_source: Counter[str] = Counter()
    characters: dict[str, int | None] = {}
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(report["results"]):
        classes[scope[index]] += 1
        if scope[index] != "attempted":
            continue
        status, reason = results[index]
        classes[status] += 1
        by_verdict[row["verdict"]][status] += 1
        if status in reasons:
            reasons[status][reason] += 1
        job = by_id.get(index)
        if job is not None:
            per_source[job.reference] += 1
            characters[job.reference] = run.characters.get(index)
        rows.append({"record": row["record"], "location": row["location"], "gate_reference": row["reference"],
                     "source_reference": job.reference if job else "", "quote_sha256": row["quote_sha256"],
                     "gate_verdict": row["verdict"], "private_verdict": status, "reason": reason,
                     "source_sha256": job.sha256 if job else "",
                     "source_characters": run.characters.get(index, "") if job else "",
                     "validator_version": version})
    quote_bearing = classes["no_gate_reference"] + classes["not_in_source_map"] + classes["attempted"]
    if (classes["attempted"] != sum(classes[status] for status in STATUSES)
            or len(scope) != classes["no_quote"] + quote_bearing
            or quote_bearing != report["quote_bearing_items"]):
        raise EvidenceError("item classes do not add up")
    coverage = (TEXT_COVERAGE.copy() if version == VALIDATOR_VERSION else
                dict.fromkeys(TEXT_COVERAGE, "coverage unverified for this validator version"))
    if "html" not in validator.get("calls", {}):
        coverage["html"] = "no HTML full-text reader reported"
    entries = source_map.entries
    return {
        "validator": validator,
        "source_map": {
            "entries": source_map.entry_count,
            "references": len(entries),
            "references_cited_by_a_quote_bearing_item": len(set(entries) & selection.cited),
            "references_cited_by_no_quote_bearing_item": len(set(entries) - selection.cited),
            "unread_key_count": source_map.unread_key_count,
        },
        "sources": [{"reference": reference, "sha256": entries[reference].sha256,
                     "media_type": (entries[reference].media_type
                                    if entries[reference].media_type in MEDIA_TYPES else "other"),
                     "kind": entries[reference].kind,
                     "items": per_source[reference], "characters": characters.get(reference)}
                    for reference in sorted(per_source)],
        "text_coverage": coverage,
        "evidence_items": len(scope),
        "items": {"without_quote": classes["no_quote"], "quote_bearing": quote_bearing,
                  "without_gate_reference": classes["no_gate_reference"],
                  "reference_not_in_source_map": classes["not_in_source_map"],
                  "attempted": classes["attempted"],
                  "compared": {"match": classes["match"], "no_match": classes["no_match"]},
                  "not_compared": classes["not_compared"]},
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
        f"{mapped['references_cited_by_no_quote_bearing_item']} by none.",
        "", "| Items | Count |", "|---|---:|",
        f"| Evidence items in the gate's scope | {summary['evidence_items']} |",
        f"| Without a quote: nothing to compare | {items['without_quote']} |",
        f"| Quote-bearing | {items['quote_bearing']} |",
        f"| No reference the gate could use: left out, unverified | {items['without_gate_reference']} |",
        f"| Reference not in the source map: left out, unverified | {items['reference_not_in_source_map']} |",
        f"| Attempted: citing a mapped reference | {items['attempted']} |",
        f"| Compared: match | {compared['match']} |",
        f"| Compared: no match | {compared['no_match']} |",
        f"| Not compared: unverified | {items['not_compared']} |",
        "", "## By current gate verdict", "",
        "| Gate verdict | Match | No match | Not compared |", "|---|---:|---:|---:|",
    ]
    lines.extend(f"| {verdict} | {counts['match']} | {counts['no_match']} | {counts['not_compared']} |"
                 for verdict, counts in summary["by_gate_verdict"].items())
    if summary["sources"]:
        lines.extend(["", "## Sources compared with", "",
                      "| Reference | Media type | Items | Characters of text read |", "|---|---|---:|---:|"])
        lines.extend(f"| {source['reference']} | {source['media_type']} | {source['items']} | "
                     f"{'' if source['characters'] is None else source['characters']} |"
                     for source in summary["sources"])
    for title, counts in (("no match", summary["no_match_reasons"]),
                          ("not compared", summary["not_compared_reasons"])):
        if counts:
            lines.extend(["", f"Reasons, {title}: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + "."])
    calls = validator.get("calls") or {}
    if calls:
        lines.extend(["", "Text read by format: " + "; ".join(f"{k}: {v}" for k, v in calls.items()) + "."])
    lines.extend(["", "What the text of each format holds: "
                  + "; ".join(f"{k}: {v}" for k, v in summary["text_coverage"].items()) + ". "
                  "A no match is a no match against that text only."])
    if "min_text_characters" in validator:
        lines.extend(["", f"Text shorter than {validator['min_text_characters']} characters is not compared "
                      "(too_little_text)."])
    if mapped["unread_key_count"]:
        lines.extend(["", f"Unknown source map fields ignored: {mapped['unread_key_count']}."])
    if summary["unreadable_records"]:
        lines.extend(["", f"Input errors: {len(summary['unreadable_records'])} records could not be "
                      "read; their items are not counted. The JSON summary lists them by path."])
    public = {key: summary[key] for key in SUMMARY_FIELDS if key in summary}
    return {"tsv": buffer.getvalue(), "json": json.dumps(public, indent=2, sort_keys=True) + "\n",
            "md": "\n".join(lines) + "\n"}


def main(argv: list[str] | None = None, *, matcher: Matcher | None = None) -> int:
    parser = _Parser(description=__doc__.split("\n\n")[0])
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
                             f"(default {WORKER_TIMEOUT:g}, at most {WORKER_TIMEOUT_MAX:g})")
    args = parser.parse_args(argv)
    try:
        if not 0 < args.worker_timeout <= WORKER_TIMEOUT_MAX:  # also refuses nan and inf
            raise _PublicError(_TIMEOUT)
        mech = load_fleet_manifest().mechs.get(args.mech)
        if mech is None:
            raise _PublicError(_UNKNOWN)
        capability = mech.capability(CAPABILITY)
        if capability is None or not capability.is_enabled:
            raise _PublicError(_DISABLED)
        config = EvidenceConfig.from_settings(capability.settings)
        target = RepositoryTarget(mech.key, args.root.expanduser().resolve(), mech.github)
        revision = target.open().head.commit.hexsha
        roots = {"Mech checkout": target.path, "claw checkout": claw_root()}
        output = args.output_dir.expanduser().absolute()
        refuse_inside(output, roots, "output directory")
        map_path = args.source_map.expanduser().absolute()
        refuse_inside(map_path, roots, "source map")
        source_map = load_source_map(map_path, roots)
        opened = set(source_map.input_ids)
        selection = collect(target.path, mech.record_globs, config, source_map, opened)
        summary = check(selection, source_map,
                        matcher or uv_matcher(args.validator_version, args.python, args.worker_timeout))
        summary = {"mech": mech.key, "repository": mech.github, "revision": revision,
                   "input_state": "checkout working tree", **summary}
        reports = render(summary)
        # A checkout can appear around the destination while the worker runs.
        refuse_inside(output, roots, "output directory")
        write_reports(output, f"evidence_source_check_{mech.key}", reports,
                      inputs=source_map.input_paths, opened=opened)
    except (SourceMapError, _PublicError) as exc:
        # A subclass may override __str__ with arbitrary private text.
        detail = str(exc) if type(exc) in (SourceMapError, _PublicError) else _WITHHELD
        print(f"evidence source check: {detail}", file=sys.stderr)
        return 2
    except Exception:
        # The underlying path, JSON, loader and matcher errors may all contain
        # private data. Never interpolate their messages, types or tracebacks.
        print(f"evidence source check: {_WITHHELD}", file=sys.stderr)
        return 2
    items, compared = summary["items"], summary["items"]["compared"]
    print(f"{mech.key} at {revision}: {items['quote_bearing']} quote-bearing items; "
          f"{items['without_gate_reference']} without a gate reference; "
          f"{items['reference_not_in_source_map']} not in the source map; {items['attempted']} attempted: "
          f"compared {compared['match'] + compared['no_match']} (match {compared['match']}, "
          f"no match {compared['no_match']}), not compared {items['not_compared']}")
    if summary["unreadable_records"]:
        print(f"  {len(summary['unreadable_records'])} records could not be read", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
