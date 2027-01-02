"""Offline contrasts for the source-map comparison of quotes with privately held text.

Every fixture is a temporary file made here. The matcher is injected for the
tabulation and command tests. The worker tests run the validator the dev extra
installs, through the worker the command uses; the tests marked as needing
0.10.0 run it through the command's own isolated uv environment, offline, and
are skipped only when uv is missing or that environment cannot be built from
uv's cache without the network.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

import pytest
import yaml

from kg_microbe_evidence import EvidenceConfig, EvidenceError, EvidenceValidator, source_check
from kg_microbe_evidence.source_check import TSV_COLUMNS, Job, SourceRun
from kg_microbe_evidence.source_map import SourceMapError, load_source_map, normalize_reference

ABSTRACT = "Alpha binds beta in synthetic cells."
CACHE = f"# PMID:1\n\n## Abstract\n\n{ABSTRACT}\n"
# Long enough to be read as an article's text (MIN_TEXT_CHARACTERS).
BODY = ("Gamma reduces delta in every synthetic culture. The synthetic cultures were grown in triplicate "
        "and sampled at fixed intervals, and every sample was measured twice by the same synthetic assay. "
        "Lambda rose while mu fell across the whole series of synthetic samples.")
JATS = (b'<?xml version="1.0"?><article><front><article-meta><abstract><p>Front matter epsilon '
        b'appears here.</p></abstract></article-meta></front><body><sec><p>' + BODY.encode()
        + b"</p></sec></body></article>")
NOTES = f"# Synthetic notes\n\n{BODY}\n".encode()
EPUB = b"PK\x03\x04synthetic archive bytes"
# A research article: the validator's full-text reader keeps the article
# region, cited-by box included, and drops its navigation and abstract.
HTML = ("<!DOCTYPE html><html><body><nav>Menu</nav><article><section class=\"abstract\"><p>Front matter "
        f"epsilon appears here.</p></section><h2>Results</h2><p>{BODY}</p><div class=\"cited-by\"><p>Cited by: "
        "Chi binds omega in another synthetic study.</p></div></article></body></html>").encode()
# A page with no article body: navigation, a list of other papers, a footer.
FURNITURE = (b"<!DOCTYPE html><html><body><nav>Menu</nav><div class=\"similar\"><p>Similar articles: "
             b"Omega binds psi in a synthetic study.</p><p>Cited by: a synthetic review.</p></div>"
             b"<footer>Synthetic publisher</footer></body></html>")
STAMP = "Downloaded from synthetic.invalid by a synthetic reader on 1 January 2026"
CONFIG = EvidenceConfig("references_cache", reference_fields=("pmid", "doi", "reference"),
                        snippet_fields=("snippet",))
LEDGER = "record\treference\tverdict\tquote_sha256\tissue\n"
LABEL = "label-a"
# Each evidence item, and what the injected matcher answers for its quote.
ITEMS = [
    ({"reference": "PMID:1", "snippet": "Alpha binds beta"}, ("match", "match")),
    ({"reference": "PMID:1", "snippet": "Zeta was absent"}, ("no_match", "part_not_found")),
    ({"reference": "doi:10.1/AB", "snippet": "Gamma reduces delta"}, ("match", "match")),
    ({"reference": "PMID:2", "snippet": "Eta binds theta"}, ("not_compared", "unsupported_format")),
    ({"reference": "PMID:3", "snippet": "Iota binds kappa"}, None),
    ({"reference": "PMID:1"}, None),
    # PMID:4 is not in the map, its DOI is.
    ({"pmid": "4", "doi": "10.1/ab", "snippet": "Nu binds xi"}, ("match", "match")),
    # PMID:4 is not in the map; both DOIs are, and two DOIs conflict.
    ({"pmid": "4", "doi": "10.1/ab", "reference": "doi:10.1/CD", "snippet": "Upsilon binds phi"},
     ("no_match", "part_not_found")),
    # Two PMIDs: the gate keeps no reference.
    ({"pmid": "5", "reference": "PMID:6", "snippet": "Rho binds sigma"}, None),
]
# The gate's verdict for each item under CONFIG.
VERDICTS = ["OK", "SNIPPET_NOT_IN_SOURCE", "MISSING_CACHE", "MISSING_CACHE", "MISSING_CACHE", "NO_QUOTE",
            "MISSING_CACHE", "MISSING_CACHE", "INVALID_EVIDENCE"]
ANSWERS = {item["snippet"]: answer for item, answer in ITEMS if answer}


def pdf(text: str) -> bytes:
    """A one-page PDF drawing `text` in a standard font, with a correct cross-reference table."""
    return pdf_stream(f"BT /F1 12 Tf 72 712 Td ({text}) Tj ET".encode())


def pdf_stream(stream: bytes, shift: int = 0) -> bytes:
    """A one-page PDF with the given content stream; `shift` misplaces every offset it records."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % (offset + shift) for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start + shift)
    return bytes(out)


# Malformed PDFs whose reading makes libraries write to stderr: misplaced
# offsets (pypdf's own warnings), and a stray brace after the text operator,
# which 0.10.0's reader logs together with raw bytes of the text.
BAD_OFFSETS = pdf_stream(b"BT /F1 12 Tf 72 712 Td (Omicron binds sigma) Tj ET", shift=7)
STRAY_BRACE = pdf_stream(b"BT /F1 12 Tf 72 712 Td (Omicron-binds-sigma) Tj } ET")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def mech(root: Path, record: str = "data/r.yaml") -> Path:
    (root / "references_cache").mkdir(parents=True)
    (root / "references_cache/PMID_1.md").write_text(CACHE)
    (root / record).parent.mkdir(parents=True)
    (root / record).write_text(yaml.safe_dump({"id": "R1", "evidence": [item for item, _ in ITEMS]}))
    return root


def store(directory: Path) -> dict[str, Path]:
    """Content-addressed files with no extension, as a private store might keep them."""
    directory.mkdir(parents=True)
    files = {}
    for name, data in (("jats", JATS), ("notes", NOTES), ("epub", EPUB), ("html", HTML), ("pdf", pdf(BODY)),
                       ("broken", b"%PDF-1.7 truncated"), ("stamp", pdf(STAMP)), ("furniture", FURNITURE),
                       ("bad_offsets", BAD_OFFSETS), ("stray_brace", STRAY_BRACE)):
        files[name] = directory / sha(data)
        files[name].write_bytes(data)
    return files


def entry(reference: str, path: Path, media_type: str, **extra) -> dict:
    return {"reference": reference, "path": str(path), "sha256": sha(path.read_bytes()), "kind": "fulltext",
            "media_type": media_type, "rights": LABEL, **extra}


def source_map(files: dict[str, Path]) -> dict:
    return {"schema_version": 1, "entries": [
        entry("PMID:1", files["jats"], "application/xml"),
        entry("DOI:10.1/ab", files["notes"], "text/markdown"),
        entry("PMID:2", files["epub"], "application/epub+zip"),
        entry("PMID:9", files["notes"], "text/markdown"),
        entry("DOI:10.1/cd", files["notes"], "text/markdown"),
    ]}


def save(path: Path, document: dict) -> Path:
    path.write_text(json.dumps(document))
    return path


class FakeMatcher:
    """Answers by raw quote, says it read 1234 characters, and keeps what it was handed."""

    def __init__(self, answers=ANSWERS):
        self.answers, self.calls = answers, []

    def __call__(self, jobs):
        self.calls.append(list(jobs))
        return SourceRun({"validator": "linkml-reference-validator", "version": "fake"},
                         {job.id: self.answers[job.quote] for job in jobs}, {job.id: 1234 for job in jobs})


def never(jobs):
    raise AssertionError("a refused input compares nothing")


@pytest.fixture
def setup(tmp_path):
    root = mech(tmp_path / "mech")
    files = store(tmp_path / "store")
    roots = {"Mech checkout": root, "claw checkout": tmp_path / "claw"}
    return root, files, roots, save(tmp_path / "map.json", source_map(files))


# The source map loader.

@pytest.mark.parametrize(("value", "expected"), [
    ("PMID:12", "PMID:12"), ("pmid:12", "PMID:12"), ("doi:10.1/AB", "DOI:10.1/ab"),
    ("https://doi.org/10.1/AB", "DOI:10.1/ab"), ("10.1/ab", "DOI:10.1/ab"),
    ("12", None), ("PMID:x", None), ("ISBN:1", None),
])
def test_map_references_are_spelled_as_the_gate_spells_them(value, expected):
    assert normalize_reference(value) == expected


def test_a_valid_map_counts_unknown_keys_without_retaining_names(setup):
    _, files, roots, path = setup
    document = json.loads(path.read_text())
    document["exporter"] = "synthetic"
    document["entries"][0]["note"] = "synthetic"
    loaded = load_source_map(save(path, document), roots)
    assert sorted(loaded.entries) == ["DOI:10.1/ab", "DOI:10.1/cd", "PMID:1", "PMID:2", "PMID:9"]
    assert loaded.entries["PMID:1"].path == files["jats"]
    assert loaded.entry_count == 5
    assert loaded.unread_key_count == 2
    assert "exporter" not in repr(loaded)


def refuse(document, files, root, tmp_path):
    """One rule broken per case; everything else about the map stays valid."""
    first = document["entries"][0]

    def relative():
        first["path"] = "store/" + files["jats"].name

    def unnormalized():
        first["path"] = str(files["jats"].parent / "x" / ".." / files["jats"].name)

    def missing():
        first["path"] = str(files["jats"].parent / ("0" * 64))

    def digest():
        first["sha256"] = "0" * 64

    def inside(directory):
        def move():
            directory.mkdir(exist_ok=True)
            copy = directory / files["jats"].name
            shutil.copy(files["jats"], copy)
            first["path"] = str(copy)
        return move

    def linked():
        link = root / "linked"
        link.symlink_to(files["jats"])
        first["path"] = str(link)

    def chained():
        # Outside, to a link inside the checkout, to the file outside again.
        inner = root / "inner"
        inner.symlink_to(files["jats"])
        outer = tmp_path / "outer"
        outer.symlink_to(inner)
        first["path"] = str(outer)

    def duplicate(**marks):
        def add():
            first.update(marks.get("first", {}))
            document["entries"].append(entry("pmid:1", files["notes"], "text/markdown", **marks.get("second", {})))
        return add

    def field(name, value):
        def change():
            first[name] = value
        return change

    def top(name, value):
        def change():
            document[name] = value
        return change

    return {
        "relative_path": (relative, "path must be absolute"),
        "unnormalized_path": (unnormalized, "path must be normalized"),
        "missing_file": (missing, "no file at the mapped path"),
        "sha256_mismatch": (digest, "does not hash to the entry's sha256"),
        "path_inside_mech_checkout": (inside(root / "copied"), "within the Mech checkout"),
        "path_inside_claw_checkout": (inside(tmp_path / "claw"), "within the claw checkout"),
        "link_inside_mech_checkout": (linked, "within the Mech checkout"),
        "link_chain_through_mech_checkout": (chained, "within the Mech checkout"),
        "two_entries_no_choice": (duplicate(), "2 entries, 0 of them selected"),
        "two_entries_two_choices": (duplicate(first={"selected": True}, second={"selected": True}),
                                     "2 entries, 2 of them selected"),
        "selected_not_boolean": (field("selected", "yes"), "selected must be true or false"),
        "reference_neither_pmid_nor_doi": (field("reference", "ISBN:1"), "reference must be"),
        "unknown_kind": (field("kind", "abstract"), "kind must be one of"),
        "media_type_not_type_subtype": (field("media_type", "xml"), "media_type must be"),
        "empty_rights_label": (field("rights", ""), "rights must be nonempty"),
        "schema_version_not_1": (top("schema_version", True), "schema_version must be 1"),
        "no_entries": (top("entries", []), "at least one entry"),
    }


CASES = list(refuse({"entries": [{}]}, {"jats": Path("/x"), "notes": Path("/y")}, Path("/r"), Path("/t")))


@pytest.mark.parametrize("case", CASES)
def test_a_map_breaking_one_rule_is_refused_whole(setup, tmp_path, case):
    root, files, roots, path = setup
    document = json.loads(path.read_text())
    breaks, message = refuse(document, files, root, tmp_path)[case]
    breaks()
    with pytest.raises(SourceMapError, match=message):
        load_source_map(save(path, document), roots)


def test_one_selected_entry_settles_a_duplicate(setup):
    _, files, roots, path = setup
    document = json.loads(path.read_text())
    document["entries"].append(entry("pmid:1", files["notes"], "text/markdown", selected=True))
    loaded = load_source_map(save(path, document), roots)
    assert loaded.entries["PMID:1"].path == files["notes"]
    assert loaded.entry_count == 6


# Selection and tabulation, with an injected matcher.

def test_every_class_has_its_own_count(setup):
    root, files, roots, path = setup
    matcher = FakeMatcher()
    loaded = load_source_map(path, roots)
    selection = source_check.collect(root, ["data/*.yaml"], CONFIG, loaded)
    assert [row["verdict"] for row in selection.report["results"]] == VERDICTS
    summary = source_check.check(selection, loaded, matcher)
    (handed,) = matcher.calls
    assert [(job.id, job.reference, job.quote) for job in handed] == [
        (0, "PMID:1", "Alpha binds beta"), (1, "PMID:1", "Zeta was absent"),
        (2, "DOI:10.1/ab", "Gamma reduces delta"), (3, "PMID:2", "Eta binds theta"),
        (6, "DOI:10.1/ab", "Nu binds xi")]
    assert {(job.path, job.sha256) for job in handed[:2]} == {(str(files["jats"]), sha(JATS))}
    assert summary["evidence_items"] == 9
    assert summary["items"] == {"without_quote": 1, "quote_bearing": 8, "without_gate_reference": 1,
                                "reference_not_in_source_map": 1, "attempted": 6,
                                "compared": {"match": 3, "no_match": 1}, "not_compared": 2}
    assert summary["no_match_reasons"] == {"part_not_found": 1}
    assert summary["not_compared_reasons"] == {"conflicting_references": 1, "unsupported_format": 1}
    assert summary["by_gate_verdict"]["OK"] == {"match": 1, "no_match": 0, "not_compared": 0}
    assert summary["by_gate_verdict"]["MISSING_CACHE"] == {"match": 2, "no_match": 0, "not_compared": 2}
    rows = summary["rows"]
    assert [(row["gate_reference"], row["source_reference"], row["private_verdict"], row["reason"])
            for row in rows] == [
        ("PMID:1", "PMID:1", "match", "match"), ("PMID:1", "PMID:1", "no_match", "part_not_found"),
        ("DOI:10.1/ab", "DOI:10.1/ab", "match", "match"), ("PMID:2", "PMID:2", "not_compared", "unsupported_format"),
        ("PMID:4", "DOI:10.1/ab", "match", "match"), ("PMID:4", "", "not_compared", "conflicting_references")]
    assert [row["source_sha256"] for row in rows] == [sha(JATS), sha(JATS), sha(NOTES), sha(EPUB), sha(NOTES), ""]
    assert [row["source_characters"] for row in rows] == [1234] * 5 + [""]


def test_uncited_map_references_are_counted_without_disclosing_identifiers(setup):
    root, _, roots, path = setup
    loaded = load_source_map(path, roots)
    summary = source_check.check(source_check.collect(root, ["data/*.yaml"], CONFIG, loaded), loaded, FakeMatcher())
    assert summary["source_map"]["references_cited_by_no_quote_bearing_item"] == 1
    assert summary["source_map"]["references_cited_by_a_quote_bearing_item"] == 4
    assert [(source["reference"], source["items"], source["characters"]) for source in summary["sources"]] == [
        ("DOI:10.1/ab", 2, 1234), ("PMID:1", 2, 1234), ("PMID:2", 1, 1234)]


def test_items_citing_unmapped_references_are_skipped_and_counted(setup):
    root, files, roots, path = setup
    loaded = load_source_map(save(path, {"schema_version": 1,
                                         "entries": [entry("PMID:9", files["notes"], "text/markdown")]}), roots)
    summary = source_check.check(source_check.collect(root, ["data/*.yaml"], CONFIG, loaded), loaded, never)
    assert summary["items"] == {"without_quote": 1, "quote_bearing": 8, "without_gate_reference": 1,
                                "reference_not_in_source_map": 7, "attempted": 0,
                                "compared": {"match": 0, "no_match": 0}, "not_compared": 0}
    assert summary["rows"] == []


@pytest.mark.parametrize("item", [
    {"pmid": "12"}, {"pmid": "PMID:12"}, {"reference": "PMID:12"}, {"reference": "pmid:12"}, {"reference": "12"},
    {"doi": "12"}, {"doi": "10.1/X"}, {"reference": "https://doi.org/10.1/X"}, {"reference": "doi:10.1/X"},
    {"doi": "PMID:12"}, {"pmid": "12", "doi": "10.1/x"}, {"reference": "PMID:12", "doi": "10.1/x"},
    {"pmid": "12", "reference": "PMID:12"}, {"doi": "10.1/x", "reference": "doi:10.1/X"}, {"reference": "ISBN:1"},
])
def test_references_are_read_as_the_gate_reads_them(tmp_path, item):
    """The gate's reference is the first one `cited_references` finds, or there is none."""
    result = EvidenceValidator(tmp_path, CONFIG).check_item({**item, "snippet": "Alpha binds beta"})
    cited = source_check.cited_references(item, CONFIG)
    if result.verdict == "UNSUPPORTED_REFERENCE":
        assert cited == []
    else:
        assert result.verdict == "MISSING_CACHE" and cited[0] == result.reference


def test_an_unsupported_gate_reference_is_not_read_as_a_citation(tmp_path, setup):
    """`PMID:1` in a `doi` slot is a value the gate could not read, even though the map lists PMID:1."""
    _, _, roots, path = setup
    root = tmp_path / "odd"
    (root / "data").mkdir(parents=True)
    (root / "data/r.yaml").write_text(yaml.safe_dump({"id": "R1", "evidence": [
        {"doi": "PMID:1", "snippet": "Alpha binds beta"}]}))
    selection = source_check.collect(root, ["data/*.yaml"], CONFIG, load_source_map(path, roots))
    (row,) = selection.report["results"]
    assert (row["verdict"], row["reference"]) == ("UNSUPPORTED_REFERENCE", "PMID:1")
    assert selection.scope == ["not_in_source_map"] and selection.jobs == []


def test_a_quote_that_drifted_from_the_gate_row_is_refused(setup, monkeypatch):
    root, _, roots, path = setup
    real = source_check.validate_corpus

    def drifted(*args, **kwargs):
        report = real(*args, **kwargs)
        report["results"][0]["quote_sha256"] = "0" * 64
        return report

    monkeypatch.setattr(source_check, "validate_corpus", drifted)
    with pytest.raises(EvidenceError, match="quote does not hash"):
        source_check.collect(root, ["data/*.yaml"], CONFIG, load_source_map(path, roots))


def test_an_unanswered_job_is_refused_not_dropped(setup):
    root, _, roots, path = setup
    loaded = load_source_map(path, roots)

    def partial(jobs):
        return SourceRun({}, {job.id: ("match", "match") for job in jobs[1:]}, {})

    with pytest.raises(EvidenceError, match="every compared item"):
        source_check.check(source_check.collect(root, ["data/*.yaml"], CONFIG, loaded), loaded, partial)


HEADER = ('{"validator": "linkml-reference-validator", "version": "0.10.0", "python": "3.13.0", '
          '"distributions": {"linkml-reference-validator": "0.10.0"}}\n')


@pytest.mark.parametrize(("text", "message"), [
    ('{"validator": "linkml-reference-validator", "version": "0.2.1"}\n', "did not report"),
    ('{"validator": "linkml-reference-validator", "version": "0.10.0"}\n', "Python version and distributions"),
    (HEADER + '{"id": 0, "status": "verified", "reason": "match", "sha256": "a", "characters": 1}\n',
     "malformed or repeated"),
    (HEADER + '{"id": 0, "status": "match", "reason": "match", "sha256": "b", "characters": 1}\n',
     "malformed or repeated"),
    (HEADER + '{"id": 0, "status": "match", "reason": "match", "sha256": "a", "characters": 1}\n' * 2,
     "malformed or repeated"),
    (HEADER, "every job"),
])
def test_worker_output_must_answer_each_job_once_for_its_own_file(text, message):
    with pytest.raises(EvidenceError, match=message):
        source_check.parse_worker_output(text, [Job(0, "PMID:1", "q", "/f", "a", "text/plain")], "0.10.0")


# The worker's own decisions, with no validator.

@pytest.mark.parametrize(("found", "message", "expected"), [
    (True, None, ("match", "match")),
    (False, "Text part not found as substring: 'q'", ("no_match", "part_not_found")),
    (False, "Text part occurs only inside longer words: 'q'", ("no_match", "inside_longer_word")),
    (False, "Supporting text is empty once editorial brackets and '...' separators are removed",
     ("not_compared", "no_quoted_text")),
    (False, "Query is empty after removing brackets and splitting", ("not_compared", "no_quoted_text")),
    (False, "Supporting text is too short: 3 non-whitespace characters", ("not_compared", "too_short")),
    (False, "Supporting text is too long for fair use: 900", ("not_compared", "too_long")),
    (False, "Supporting text contiguous part is too long for fair use: 90", ("not_compared", "part_too_long")),
    (False, "Reference has no content", ("not_compared", "no_source_text")),
])
def test_a_quote_rejected_before_comparing_is_not_compared(found, message, expected):
    from kg_microbe_evidence import source_check_worker

    assert source_check_worker.outcome(found, message) == expected


class StubHTML:
    """An HTML reader whose lenient call finds text where the full-text call finds none."""

    def extract(self, data, content_type=None):
        return "Similar articles: Omega binds psi. " * 10

    def extract_full_text(self, data):
        return None


class StubAPI:
    HTMLExtractor = StubHTML

    @staticmethod
    def resolve_format(media_type, url, hint):
        return "text" if media_type == "text/plain" else "html"

    @staticmethod
    def sniff_format(data):
        return None


def test_worker_reads_html_with_the_full_text_reader_only():
    from kg_microbe_evidence import source_check_worker

    assert source_check_worker.read_text(FURNITURE, "text/html", StubAPI()) == (None, "", "no_text_extracted", 0)


# The worker, against the validator the dev extra installs.

def run_worker(expected: str, jobs: list[Job]) -> subprocess.CompletedProcess:
    payload = "".join(json.dumps(job.__dict__) + "\n" for job in jobs)
    return subprocess.run([sys.executable, "-I", str(source_check.WORKER), expected], input=payload,
                          text=True, capture_output=True, check=False)


@pytest.fixture
def installed():
    pytest.importorskip("linkml_reference_validator")
    from importlib.metadata import version

    return version("linkml-reference-validator")


@pytest.mark.parametrize("opening", [
    pytest.param(b"", id="article"),
    pytest.param(b"<pmc-articleset>", id="wrapped"),
    pytest.param(b"<!-- export -->\n<pmc-articleset>", id="comment"),
    pytest.param(b'<pmc-articleset xmlns:xlink="http://www.w3.org/1999/xlink">', id="namespace"),
    pytest.param(b"<!DOCTYPE pmc-articleset>\n<pmc-articleset>", id="doctype"),
    pytest.param(b"<!DOCTYPE export>", id="stale-doctype"),
    pytest.param(b"<!DOCTYPE export [<!ELEMENT export ANY><!-- ]> -->]><?note ok?><pmc-articleset>",
                 id="stale-doctype-subset"),
    pytest.param(b"<!DOCTYPE pmc-articleset[]><pmc-articleset>", id="empty-subset"),
    pytest.param(b"<!DOCTYPE pmc-articleset[<!ELEMENT pmc-articleset ANY>]><pmc-articleset>",
                 id="populated-subset"),
])
def test_declaration_free_jats_cannot_match_abstract_as_plain_text(tmp_path, installed, opening):
    data = JATS.split(b"?>", 1)[1]
    if b"<pmc-articleset" in opening:
        data += b"</pmc-articleset>"
    data = opening + data
    path = tmp_path / "article"
    path.write_bytes(data)
    quotes = ["Front matter epsilon appears here"] * 3 + ["Gamma reduces delta"]
    jobs = [Job(i, "PMID:1", quotes[i], str(path), sha(data), media)
            for i, media in enumerate(("text/plain", "text/markdown", "application/xml", "text/xml"))]
    completed = run_worker(installed, jobs)
    assert completed.returncode == 0, completed.stderr
    results = source_check.parse_worker_output(completed.stdout, jobs, installed).results
    assert results[0] == results[1] == ("not_compared", "media_type_mismatch")
    assert results[2][0] == "no_match"
    assert results[3] == ("match", "match")


@pytest.mark.parametrize("prefix", [
    b'<!-- export --><?source pmc?><j:pmc-articleset xmlns:j="urn:test">',
    b'<pmc-articleset xmlns="urn:test">',
    b'<!DOCTYPE j:pmc-articleset SYSTEM "local.dtd">',
    b'<!DOCTYPE article[]>',
    '<!DOCTYPE export SYSTEM "a>b" [<!ENTITY note "]>">]><!-- note --><π:article>'.encode(),
    '<π:pmc-articleset xmlns:π="urn:test">'.encode(),
    '<文:article xmlns:文="urn:test">'.encode(),
    '<!DOCTYPE e\u0301:article[]>'.encode(),
])
@pytest.mark.parametrize("media_type", ["text/plain", "text/markdown"])
def test_article_set_root_or_doctype_with_namespace_rejects_prose(prefix, media_type):
    from kg_microbe_evidence import source_check_worker

    result = source_check_worker.read_text(prefix + BODY.encode(), media_type, StubAPI())
    assert result == (None, "", "media_type_mismatch", 0)


@pytest.mark.parametrize("opening", [
    "<pmc-articleset-notes>", "<π:article-notes>", "<article[notes]>", "<some text:article>",
    "<!DOCTYPE export><article-notes>", "<!DOCTYPE export><notes><article>",
])
def test_article_set_name_must_end_at_a_tag_boundary(opening):
    from kg_microbe_evidence import source_check_worker

    prose = opening + " " + BODY
    assert source_check_worker.read_text(prose.encode(), "text/markdown", StubAPI())[0] == prose


@pytest.mark.parametrize("version", ["0.10.0", "0.2.1"])
def test_coverage_depends_on_reported_validator_version(setup, version):
    from kg_microbe_evidence.source_check_worker import CALLS

    root, _, roots, path = setup
    loaded = load_source_map(path, roots)
    selection = source_check.collect(root, ["data/*.yaml"], CONFIG, loaded)

    def offline(jobs):
        header = {"validator": "linkml-reference-validator", "version": version, "calls": CALLS,
                  "python": "3.13.0", "distributions": {"linkml-reference-validator": version}}
        rows = [{"id": job.id, "sha256": job.sha256, "characters": 500,
                 "status": "match", "reason": "match"} for job in jobs]
        return source_check.parse_worker_output("\n".join(map(json.dumps, [header, *rows])), jobs, version)

    summary = source_check.check(selection, loaded, offline)
    reports = source_check.render(dict(summary, mech="sample", repository="example/sample", revision="abc"))
    coverage = json.loads(reports["json"])["text_coverage"]
    assert set(coverage) == {"xml", "html", "pdf", "text"}
    if version == "0.10.0":
        assert "JATS body and tables" in coverage["xml"]
        assert "article-body container" in reports["md"]
    else:
        assert all("unverified" in value for value in coverage.values())
        assert "unverified" in reports["md"] and "JATS body" not in reports["md"]


def test_missing_html_reader_does_not_claim_body_coverage(setup):
    from kg_microbe_evidence import source_check_worker

    api = StubAPI()
    api.HTMLExtractor = object
    assert source_check_worker.read_text(HTML, "text/html", api)[2] == "no_full_text_reader"
    assert source_check_worker.read_text(BODY.encode(), "text/markdown", api)[0] == BODY
    root, _, roots, path = setup
    loaded = load_source_map(path, roots)
    selection = source_check.collect(root, ["data/*.yaml"], CONFIG, loaded)
    summary = source_check.check(selection, loaded, FakeMatcher())
    assert "no HTML full-text reader" in summary["text_coverage"]["html"]


def test_worker_reads_each_format_with_the_validators_own_code(tmp_path, installed):
    from linkml_reference_validator.etl.extract.html import HTMLExtractor

    files = store(tmp_path / "store")
    jobs = [
        Job(0, "PMID:1", "Gamma reduces delta", str(files["jats"]), sha(JATS), "application/xml"),
        Job(1, "PMID:1", "Zeta was absent", str(files["jats"]), sha(JATS), "application/xml"),
        Job(2, "DOI:10.1/ab", "Gamma reduces delta", str(files["notes"]), sha(NOTES), "text/markdown"),
        Job(3, "PMID:2", "Gamma reduces delta", str(files["epub"]), sha(EPUB), "application/epub+zip"),
        Job(4, "PMID:4", "Gamma reduces delta", str(files["jats"]), sha(JATS), "application/pdf"),
        Job(5, "PMID:5", "Gamma reduces delta", str(files["notes"]), sha(NOTES), "text/plain"),
        Job(6, "PMID:6", "Gamma reduces delta", str(files["html"]), sha(HTML), "text/html"),
        Job(7, "PMID:7", "Gamma reduces delta", str(files["pdf"]), sha(pdf(BODY)), "application/pdf"),
        Job(8, "PMID:8", "Gamma reduces delta", str(files["broken"]), sha(b"%PDF-1.7 truncated"), "application/pdf"),
        Job(9, "PMID:9", "synthetic reader", str(files["stamp"]), sha(pdf(STAMP)), "application/pdf"),
        Job(10, "PMID:10", "[editorial note]", str(files["notes"]), sha(NOTES), "text/plain"),
    ]
    completed = run_worker(installed, jobs)
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == ""
    run = source_check.parse_worker_output(completed.stdout, jobs, installed)
    html = ("match", "match") if hasattr(HTMLExtractor, "extract_full_text") else ("not_compared",
                                                                                   "no_full_text_reader")
    assert run.results == {
        0: ("match", "match"),
        1: ("no_match", "part_not_found"),
        2: ("match", "match"),
        3: ("not_compared", "unsupported_format"),
        4: ("not_compared", "media_type_mismatch"),
        5: ("match", "match"),
        6: html,
        7: ("match", "match"),
        8: ("not_compared", run.results[8][1]),
        9: ("not_compared", "too_little_text"),
        10: ("not_compared", "no_quoted_text"),
    }
    assert run.results[8][1] in {"no_text_extracted", "extraction_failed"}
    assert run.characters[2] == len(NOTES.decode()) and run.characters[3] == 0
    assert 0 < run.characters[9] < run.validator["min_text_characters"] <= run.characters[7]
    assert ("html" in run.validator["calls"]) == hasattr(HTMLExtractor, "extract_full_text")
    assert run.validator["distributions"]["linkml-reference-validator"] == installed
    for word in ("Gamma", "Zeta", "epsilon", "Synthetic", "synthetic"):
        assert word not in completed.stdout


def test_worker_stops_when_a_file_changed_after_the_map_was_read(tmp_path, installed):
    files = store(tmp_path / "store")
    completed = run_worker(installed, [Job(0, "PMID:1", "Gamma reduces delta", str(files["jats"]), sha(NOTES),
                                           "application/xml")])
    assert completed.returncode == 2 and completed.stdout == ""
    assert completed.stderr == ("source check worker: input line 1: the mapped file no longer has the "
                                "sha256 the map records\n")


def malformed_then_changed(files: dict[str, Path]) -> list[Job]:
    """Two malformed PDFs a library complains about, then a file that changed: the run stops."""
    return [Job(0, "PMID:1", "Omicron binds sigma", str(files["bad_offsets"]), sha(BAD_OFFSETS), "application/pdf"),
            Job(1, "PMID:1", "Omicron binds sigma", str(files["stray_brace"]), sha(STRAY_BRACE), "application/pdf"),
            Job(2, "PMID:2", "q", str(files["notes"]), "0" * 64, "text/plain")]


REFUSAL = "source check worker: input line 3: the mapped file no longer has the sha256 the map records"


def test_worker_stderr_carries_its_own_refusal_and_no_library_output(tmp_path, installed):
    completed = run_worker(installed, malformed_then_changed(store(tmp_path / "store")))
    assert completed.returncode == 2 and completed.stdout == ""
    assert completed.stderr == REFUSAL + "\n"


def test_a_real_worker_refusal_is_what_the_command_reports(tmp_path, installed, monkeypatch):
    files = store(tmp_path / "store")
    monkeypatch.setattr(source_check, "worker_command",
                        lambda *args: [sys.executable, "-I", str(source_check.WORKER), installed])
    with pytest.raises(EvidenceError) as raised:
        source_check.uv_matcher(installed)(malformed_then_changed(files))
    assert str(raised.value) == f"source check worker exited 2: {REFUSAL}"


def test_worker_names_an_unexpected_error_by_its_class_only(monkeypatch):
    from kg_microbe_evidence import source_check_worker

    def explode(expected_version, lines):
        raise RuntimeError("Omicron binds sigma")

    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(source_check_worker, "run", explode)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert source_check_worker.main(["0.10.0"], out=out, err=err) == 2
    assert err.getvalue() == "source check worker: unexpected RuntimeError; its message is withheld\n"
    assert "Omicron" not in out.getvalue() + err.getvalue()


def test_worker_refuses_a_different_validator_version(tmp_path, installed):
    files = store(tmp_path / "store")
    completed = run_worker("0.0.0", [Job(0, "PMID:1", "q", str(files["notes"]), sha(NOTES), "text/plain")])
    assert completed.returncode == 2 and completed.stdout == ""
    assert completed.stderr.startswith("source check worker: ") and "expected 0.0.0" in completed.stderr


# The worker in the command's own environment: validator 0.10.0, built offline.

@pytest.fixture(scope="session")
def offline_environment():
    """Skip unless uv can build the 0.10.0 environment from its cache alone."""
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    probe = [*source_check.worker_command("0.10.0")[:-4], "python", "-I", "-c", "import linkml_reference_validator"]
    completed = subprocess.run(probe, capture_output=True, text=True, check=False, timeout=600,
                               env={**os.environ, "UV_OFFLINE": "1"})
    if completed.returncode:
        pytest.skip("the validator 0.10.0 environment cannot be built offline from the uv cache")


@pytest.fixture
def offline_matcher(offline_environment, monkeypatch):
    monkeypatch.setenv("UV_OFFLINE", "1")
    return source_check.uv_matcher("0.10.0")


def test_validator_0_10_0_reads_each_format_as_the_summary_says(tmp_path, offline_matcher):
    files = store(tmp_path / "store")
    jobs = [
        Job(0, "PMID:1", "Gamma reduces delta", str(files["jats"]), sha(JATS), "application/xml"),
        Job(1, "PMID:1", "Front matter epsilon appears here", str(files["jats"]), sha(JATS), "application/xml"),
        Job(2, "PMID:2", "Gamma reduces delta", str(files["html"]), sha(HTML), "text/html"),
        Job(3, "PMID:2", "Front matter epsilon appears here", str(files["html"]), sha(HTML), "text/html"),
        Job(4, "PMID:3", "Similar articles", str(files["furniture"]), sha(FURNITURE), "text/html"),
        Job(5, "PMID:4", "synthetic reader", str(files["stamp"]), sha(pdf(STAMP)), "application/pdf"),
        Job(6, "PMID:5", "[editorial note]", str(files["jats"]), sha(JATS), "application/xml"),
        Job(7, "PMID:6", "Gamma [strongly] reduces delta", str(files["jats"]), sha(JATS), "application/xml"),
        Job(8, "PMID:2", "Chi binds omega", str(files["html"]), sha(HTML), "text/html"),
        Job(9, "PMID:2", "Menu", str(files["html"]), sha(HTML), "text/html"),
    ]
    run = offline_matcher(jobs)
    assert run.validator["version"] == "0.10.0"
    assert run.validator["calls"]["html"] == "HTMLExtractor.extract_full_text"
    assert run.results == {
        0: ("match", "match"),
        1: ("no_match", "part_not_found"),
        2: ("match", "match"),
        3: ("no_match", "part_not_found"),
        4: ("not_compared", "no_text_extracted"),
        5: ("not_compared", "too_little_text"),
        6: ("not_compared", "no_quoted_text"),
        7: ("match", "match"),
        8: ("match", "match"),
        9: ("no_match", "part_not_found"),
    }


def test_validator_0_10_0_log_lines_never_reach_the_diagnostic(tmp_path, offline_matcher):
    with pytest.raises(EvidenceError) as raised:
        offline_matcher(malformed_then_changed(store(tmp_path / "store")))
    assert str(raised.value) == f"source check worker exited 2: {REFUSAL}"


# The command.

def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                           "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def habitat(tmp_path, monkeypatch):
    root = mech(tmp_path / "HabitatMech", "data/habitats/r.yaml")
    (root / "curation").mkdir()
    (root / "curation/evidence_known_findings.tsv").write_text(LEDGER)
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Offline fixture")
    git(root, "config", "user.email", "offline-fixture.invalid")
    git(root, "remote", "add", "origin", "https://github.com/CultureBotAI/HabitatMech.git")
    git(root, "add", ".")
    git(root, "commit", "-m", "Synthetic records")
    (tmp_path / "claw").mkdir()
    monkeypatch.setattr(source_check, "claw_root", lambda: tmp_path / "claw")
    files = store(tmp_path / "store")
    return root, files, save(tmp_path / "map.json", source_map(files))


def command(root: Path, path: Path, out: Path, mech: str = "habitatmech") -> list[str]:
    return ["--mech", mech, "--root", str(root), "--source-map", str(path), "--output-dir", str(out)]


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file and link under `root`, git metadata included, by relative path."""
    found = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            found[relative] = b"link:" + os.readlink(path).encode()
        elif path.is_file():
            found[relative] = path.read_bytes()
        else:
            found[relative] = b"directory"
    return found


def test_cli_writes_counts_and_hashes_and_no_text(habitat, tmp_path, capsys):
    root, _, path = habitat
    out = tmp_path / "out"
    before = snapshot(root)
    assert source_check.main(command(root, path, out), matcher=FakeMatcher()) == 0
    assert snapshot(root) == before
    summary = json.loads((out / "evidence_source_check_habitatmech.json").read_text())
    assert summary["revision"] == git(root, "rev-parse", "HEAD")
    # The manifest reads only the reference field here: the item citing a
    # pmid and a doi slot has no gate reference, and the one also citing
    # doi:10.1/CD there is compared with that DOI.
    assert summary["items"] == {"without_quote": 1, "quote_bearing": 8, "without_gate_reference": 1,
                                "reference_not_in_source_map": 2, "attempted": 5,
                                "compared": {"match": 2, "no_match": 2}, "not_compared": 1}
    rows = [row.split("\t") for row in (out / "evidence_source_check_habitatmech.tsv").read_text().splitlines()]
    assert rows[0] == list(TSV_COLUMNS) and len(rows) == 6
    assert {row[TSV_COLUMNS.index("source_characters")] for row in rows[1:]} == {"1234"}
    markdown = (out / "evidence_source_check_habitatmech.md").read_text()
    assert "| No reference the gate could use: left out, unverified | 1 |" in markdown
    assert "| Reference not in the source map: left out, unverified | 2 |" in markdown
    assert "| Compared: no match | 2 |" in markdown and "| Not compared: unverified | 1 |" in markdown
    assert "| DOI:10.1/cd | text/markdown | 1 | 1234 |" in markdown
    stdout = capsys.readouterr().out
    assert "5 attempted: compared 4 (match 2, no match 2), not compared 1" in stdout
    written = "".join(file.read_text() for file in out.iterdir()) + stdout
    for text in ("Alpha", "Zeta", "Gamma", "Eta binds", "synthetic culture", "Upsilon"):
        assert text not in written
    loaded = load_source_map(path, {"Mech checkout": root})
    assert loaded.entries["PMID:1"].rights == LABEL
    assert LABEL not in written
    assert {row["kind"] for row in summary["sources"]} == {"fulltext"}
    guide = (Path(__file__).parents[1] / "docs/guides/EVIDENCE_REFERENCE_VALIDATION.md").read_text()
    assert "reports omit `rights`" in guide


@pytest.mark.parametrize("change", ["checkout", "parent-link", "output-link", "unchanged"])
def test_recheck_report_directory_after_matching(habitat, tmp_path, capsys, change):
    root, _, path = habitat
    parent = tmp_path / "results"
    out = parent / "reports"
    out.mkdir(parents=True)
    previous = out / "evidence_source_check_habitatmech.tsv"
    previous.write_bytes(b"earlier report\n")
    original = tmp_path / "original"

    def match(jobs):
        if change == "checkout":
            git(parent, "init", "-b", "main")
            git(parent, "-c", "user.name=Fixture", "-c", "user.email=fixture.invalid",
                "commit", "--allow-empty", "-m", "Local fixture")
        elif change in ("parent-link", "output-link"):
            moved = parent if change == "parent-link" else out
            moved.rename(original)
            moved.symlink_to(root)
        return FakeMatcher()(jobs)

    before = snapshot(root)
    code = source_check.main(command(root, path, out), matcher=match)
    assert snapshot(root) == before
    if change == "unchanged":
        assert code == 0
        assert previous.read_bytes() != b"earlier report\n"
        assert {p.suffix for p in out.iterdir()} == {".tsv", ".json", ".md"}
    else:
        assert code == 2
        assert "output directory is within" in capsys.readouterr().err
        saved = {"checkout": out, "parent-link": original / "reports", "output-link": original}[change]
        assert snapshot(saved) == {previous.name: b"earlier report\n"}



def test_source_check_guide_explains_what_a_refusal_proves():
    # An allowed message alone cannot identify which code wrote the line.
    line = "source check worker: input line 3: the mapped file cannot be read"
    assert line in str(source_check._worker_failure(2, line))
    guide = Path(__file__).resolve().parents[1] / "docs/guides/EVIDENCE_REFERENCE_VALIDATION.md"
    text = " ".join(guide.read_text().split())
    assert "cannot identify the writer" in text
    assert "keep the output directory in place" in text.casefold()


def test_cli_prints_only_the_recognized_refusal_when_the_worker_fails(habitat, tmp_path, capsys, monkeypatch):
    root, _, path = habitat
    library = "Could not read PDF: PdfReadError: b'Omicron-binds-sigma) Tj } ET'"
    refusal = "source check worker: input line 3: the mapped file no longer has the sha256 the map records"
    startup = "source check worker: input line 1 is not a source check job"
    script = (f"import sys; print({startup!r}, file=sys.stderr); print({library!r}, file=sys.stderr); "
              f"print({refusal!r}, file=sys.stderr); sys.exit(2)")
    monkeypatch.setattr(source_check, "worker_command", lambda *args: [sys.executable, "-I", "-c", script])
    assert source_check.main(command(root, path, tmp_path / "out")) == 2
    assert capsys.readouterr().err == f"evidence source check: source check worker exited 2: {refusal}\n"


def test_cli_withholds_a_failed_workers_other_output(habitat, tmp_path, capsys, monkeypatch):
    root, _, path = habitat
    script = "import sys; print('Omicron binds sigma', file=sys.stderr); sys.exit(1)"
    monkeypatch.setattr(source_check, "worker_command", lambda *args: [sys.executable, "-I", "-c", script])
    assert source_check.main(command(root, path, tmp_path / "out")) == 2
    err = capsys.readouterr().err
    assert "no message of its own" in err and "Omicron" not in err
    assert all(word in err for word in ("uv", "cache", "offline"))


def test_missing_uv_gives_an_offline_hint_without_the_private_path(habitat, tmp_path, capsys, monkeypatch):
    root, _, path = habitat
    monkeypatch.setattr(source_check, "worker_command", lambda *args: [str(tmp_path / "private-builder")])
    assert source_check.main(command(root, path, tmp_path / "out")) == 2
    err = capsys.readouterr().err
    assert all(word in err for word in ("uv", "cache", "offline"))
    assert "private-builder" not in err


def test_checkout_identity_through_an_unresolved_root_alias(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    with pytest.raises(SourceMapError, match="within the Mech checkout"):
        source_check.refuse_inside(root / "new", {"Mech checkout": alias}, "output directory")


def test_directory_link_through_checkout_and_back_out(setup, tmp_path):
    root, files, roots, path = setup
    (root / "inner").symlink_to("../store")
    (tmp_path / "outer").symlink_to("mech/inner")
    document = source_map(files)
    document["entries"][0]["path"] = str(tmp_path / "outer" / files["jats"].name)
    with pytest.raises(SourceMapError, match="within the Mech checkout"):
        load_source_map(save(path, document), roots)


def spell(root: Path, tmp_path: Path, how: str) -> Path:
    """Another name for the Mech checkout's `data` directory."""
    if how == "letter_case":
        other = root.parent / root.name.swapcase()
        if not other.exists():
            pytest.skip("this file system is case-sensitive, so a differently cased name is another directory")
        return other / "data"
    if how == "data_volume":
        other = Path("/System/Volumes/Data" + str(root))
        if not other.exists():
            pytest.skip("no /System/Volumes/Data name for this path (macOS only)")
        return other / "data"
    link = tmp_path / "elsewhere"
    link.symlink_to(root / "data")
    return link


@pytest.mark.parametrize("how", ["letter_case", "data_volume", "link_from_outside"])
@pytest.mark.parametrize("what", ["map entry", "source map", "output directory"])
def test_cli_refuses_a_checkout_path_however_it_is_spelled(habitat, tmp_path, capsys, what, how):
    root, files, path = habitat
    data = spell(root, tmp_path, how)
    out = tmp_path / "out"
    if what == "map entry":
        shutil.copy(files["jats"], root / "data/copied")
        document = json.loads(path.read_text())
        document["entries"][0]["path"] = str(data / "copied")
        save(path, document)
    elif what == "source map":
        shutil.copy(path, root / "data/map.json")
        path = data / "map.json"
    else:
        out = data / "reports"
    assert source_check.main(command(root, path, out), matcher=never) == 2
    assert "within the Mech checkout" in capsys.readouterr().err
    assert not (root / "data/reports").exists()


@pytest.mark.parametrize("metadata", ["directory", "file"])
@pytest.mark.parametrize("what", ["map entry", "source map", "output directory"])
def test_cli_refuses_a_path_inside_any_other_git_checkout(habitat, tmp_path, capsys, what, metadata):
    root, files, path = habitat
    other = tmp_path / "other"
    (other / "sub").mkdir(parents=True)
    if metadata == "directory":
        git(other, "init", "-b", "main")
    else:
        (other / ".git").write_text("gitdir: /nonexistent/worktrees/other\n")
    out = tmp_path / "out"
    if what == "map entry":
        shutil.copy(files["jats"], other / "sub/copied")
        document = json.loads(path.read_text())
        document["entries"][0]["path"] = str(other / "sub/copied")
        save(path, document)
    elif what == "source map":
        path = Path(shutil.copy(path, other / "sub/map.json"))
    else:
        out = other / "sub/reports"
    assert source_check.main(command(root, path, out), matcher=never) == 2
    assert f"{what if what != 'map entry' else 'path'} is within a git checkout" in capsys.readouterr().err
    assert not (other / "sub/reports").exists()


@pytest.mark.parametrize("place", ["Mech checkout", "claw checkout"])
def test_cli_refuses_an_output_directory_inside_a_checkout(habitat, tmp_path, capsys, place):
    root, _, path = habitat
    out = (root if place == "Mech checkout" else tmp_path / "claw") / "reports"
    assert source_check.main(command(root, path, out), matcher=never) == 2
    assert f"output directory is within the {place}" in capsys.readouterr().err
    assert not out.exists()


def test_cli_refuses_a_map_entry_inside_the_mech_checkout(habitat, tmp_path, capsys):
    root, files, path = habitat
    document = json.loads(path.read_text())
    copy = root / "copied"
    shutil.copy(files["jats"], copy)
    document["entries"][0]["path"] = str(copy)
    out = tmp_path / "out"
    assert source_check.main(command(root, save(path, document), out), matcher=never) == 2
    assert "within the Mech checkout" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize("place", ["Mech checkout", "claw checkout"])
def test_cli_refuses_a_source_map_kept_inside_a_checkout(habitat, tmp_path, capsys, place):
    root, _, path = habitat
    directory = root if place == "Mech checkout" else tmp_path / "claw"
    directory.mkdir(exist_ok=True)
    kept = directory / "map.json"
    shutil.copy(path, kept)
    out = tmp_path / "out"
    assert source_check.main(command(root, kept, out), matcher=never) == 2
    assert f"source map is within the {place}" in capsys.readouterr().err
    assert not out.exists()


def test_cli_refuses_a_map_with_a_changed_file_and_compares_nothing(habitat, tmp_path, capsys):
    root, files, path = habitat
    files["notes"].write_bytes(NOTES + b"appended")
    out = tmp_path / "out"
    assert source_check.main(command(root, path, out), matcher=never) == 2
    assert "does not hash to the entry's sha256" in capsys.readouterr().err
    assert not out.exists()


def test_cli_lists_an_unreadable_record_by_path_only(habitat, tmp_path, capsys):
    root, _, path = habitat
    broken = root / "data/habitats/broken.yaml"
    broken.write_text("id: R2\nevidence: [{reference: PMID:1, snippet: Omicron binds sigma\n")
    out = tmp_path / "out"
    assert source_check.main(command(root, path, out), matcher=FakeMatcher()) == 2
    summary = json.loads((out / "evidence_source_check_habitatmech.json").read_text())
    assert [entry["record"] for entry in summary["unreadable_records"]] == ["data/habitats/broken.yaml"]
    written = "".join(file.read_text() for file in out.iterdir()) + "".join(capsys.readouterr())
    assert "Omicron" not in written


@pytest.mark.parametrize("seconds", ["0", "-1", "nan", "inf", "1e300", "86401"])
def test_cli_refuses_a_worker_timeout_out_of_bounds(habitat, tmp_path, capsys, seconds):
    root, _, path = habitat
    out = tmp_path / "out"
    assert source_check.main([*command(root, path, out), "--worker-timeout", seconds], matcher=never) == 2
    assert "--worker-timeout must be more than 0 and at most 86400 seconds" in capsys.readouterr().err
    assert not out.exists()


def test_cli_refuses_a_mech_without_the_gate(habitat, tmp_path, capsys):
    root, _, path = habitat
    assert source_check.main(command(root, path, tmp_path / "o", "traitmech"), matcher=never) == 2
    assert "not enabled" in capsys.readouterr().err


PRIVATE = "CedarPrivateProbe"


@pytest.mark.parametrize("case", [
    "report-is-map", "report-is-article",
    "success", "real-worker", "header", "unknown-reason", "unknown-format", "uncited",
    "no-map", "long-map", "not-json", "duplicate-key", "bad-utf8", "long-article", "no-article",
    "wrong-digest", "read-error", "map-error", "invalid-kind", "duplicate-choice",
    "worker-error", "forged-worker-line", "bad-result", "map-exception", "command-exception", "write-error", "long-output",
])
def test_private_marker_never_leaves_the_check(habitat, tmp_path, monkeypatch, capfd, caplog, case, request):
    """Check all channels together, including errors with plausible worker prefixes."""
    from kg_microbe_evidence import source_map as maps

    root, _, _ = habitat
    folder = tmp_path / PRIVATE
    folder.mkdir()
    path = folder / f"{PRIVATE}.json"
    article = folder / f"{PRIVATE}.txt"
    article.write_text(f"{PRIVATE} {BODY}")
    out = tmp_path / f"out-{PRIVATE}"
    item = entry("PMID:1", article, "text/plain", rights=PRIVATE)
    item[PRIVATE] = str(article)
    document = {"schema_version": 1, "entries": [item], str(article): PRIVATE}
    matcher = FakeMatcher()

    def fault(*args, **kwargs):
        raise OSError(5, PRIVATE, str(article))

    if case == "real-worker":
        installed = request.getfixturevalue("installed")
        monkeypatch.setattr(source_check, "worker_command",
                            lambda *args: [sys.executable, "-I", str(source_check.WORKER), installed])
        matcher = None
    elif case == "uncited":
        document["entries"].append(entry(f"DOI:10.1/{PRIVATE}", article, "text/plain"))
    elif case == "unknown-format":
        item["media_type"] = f"application/{PRIVATE}"
    elif case in ("header", "unknown-reason"):
        def matcher(jobs):
            metadata = {"validator": "linkml-reference-validator", "version": "0.10.0",
                        PRIVATE: PRIVATE, "calls": {"html": PRIVATE}, "python": PRIVATE,
                        "settings": {"pdf_backend": PRIVATE}, "distributions": {PRIVATE: PRIVATE}}
            results = {job.id: ("no_match", PRIVATE if case == "unknown-reason" else "other") for job in jobs}
            return SourceRun(metadata, results, {job.id: 123 for job in jobs})
    elif case == "long-article":
        item["path"] = str(folder / (PRIVATE * 40))
    elif case == "no-article":
        article.unlink()
    elif case == "wrong-digest":
        item["sha256"] = "0" * 64
    elif case == "read-error":
        monkeypatch.setattr(maps, "file_sha256", fault)
    elif case == "map-error":
        monkeypatch.setattr(source_check, "load_source_map", fault)
    elif case == "invalid-kind":
        item.update(reference=f"DOI:10.1/{PRIVATE}", kind=PRIVATE)
    elif case == "duplicate-choice":
        item["reference"] = f"DOI:10.1/{PRIVATE}"
        document["entries"].append(item.copy())
    elif case == "worker-error":
        matcher = fault
    elif case == "forged-worker-line":
        script = f"import sys; sys.stderr.write('source check worker: {PRIVATE}'); sys.exit(2)"
        monkeypatch.setattr(source_check, "worker_command", lambda *a: [sys.executable, "-I", "-c", script])
        matcher = None
    elif case == "map-exception":
        def map_failure(*args):
            raise SourceMapError(PRIVATE)
        monkeypatch.setattr(source_check, "load_source_map", map_failure)
    elif case == "command-exception":
        def matcher(jobs):
            raise source_check._PublicError(PRIVATE)
    elif case == "bad-result":
        def matcher(jobs):
            raise EvidenceError(PRIVATE)
    elif case == "write-error":
        monkeypatch.setattr(source_check.os, "replace", fault)
    elif case == "long-output":
        out = folder / (PRIVATE * 40)
    if case in ("report-is-map", "report-is-article"):
        out = folder
        target = out / "evidence_source_check_habitatmech.md"
        if case == "report-is-map":
            path = target
        else:
            article.rename(target)
            item["path"] = str(target)
    save(path, document)
    if case == "no-map":
        path.unlink()
    elif case == "long-map":
        path = folder / (PRIVATE * 40)
    elif case == "not-json":
        path.write_text("{" + PRIVATE)
    elif case == "duplicate-key":
        # The extra map key contains a full private path. Repeat it verbatim.
        path.write_text("{" + json.dumps(str(article)) + ": 0, " + path.read_text()[1:])
    elif case == "bad-utf8":
        path.write_bytes(b"\xff" + PRIVATE.encode())

    inputs = snapshot(folder)
    args = command(root, path, out)
    if case == "real-worker":
        # This worker runs in the dev interpreter, outside the isolated CLI environment.
        args.extend(["--validator-version", installed])
    status = source_check.main(args, matcher=matcher)
    assert snapshot(folder) == inputs
    stdout, stderr = capfd.readouterr()
    reports = [] if case == "long-output" or not out.exists() else [p for p in out.iterdir() if p.parent != folder or p.name not in inputs]
    for channel in (stdout, stderr, caplog.text, *(p.read_text() for p in reports)):
        assert PRIVATE.casefold() not in channel.casefold()
    if case in ("success", "real-worker", "header", "unknown-format", "uncited"):
        assert status == 0 and stdout and not stderr
        assert {file.suffix for file in reports} == {".tsv", ".json", ".md"}
        summary = json.loads((out / "evidence_source_check_habitatmech.json").read_text())
        if case == "real-worker":
            assert summary["validator"]["version"] == installed
            assert summary["validator"]["distributions"]["linkml-reference-validator"] == installed
        assert summary["source_map"]["unread_key_count"] == 2
        assert "unread_keys" not in summary["source_map"]
        assert summary["items"]["attempted"] == 2
        assert "Unknown source map fields ignored: 2." in (out / "evidence_source_check_habitatmech.md").read_text()
    else:
        assert status == 2 and stderr and not reports


def test_worker_does_not_echo_untrusted_exception_text_or_class(monkeypatch):
    from kg_microbe_evidence import source_check_worker as worker

    for fault in (worker.WorkerError(PRIVATE), type(PRIVATE, (Exception,), {})(PRIVATE)):
        def explode(*args):
            raise fault

        monkeypatch.setattr(worker, "run", explode)
        monkeypatch.setattr(sys, "stdin", io.StringIO(""))
        stdout, stderr = io.StringIO(), io.StringIO()
        assert worker.main(["0.10.0"], out=stdout, err=stderr) == 2
        assert PRIVATE not in stdout.getvalue() + stderr.getvalue()


def test_bad_cli_argument_does_not_echo_private_values(capfd):
    with pytest.raises(SystemExit) as exc:
        source_check.main(["--worker-timeout", PRIVATE])
    assert exc.value.code == 2
    assert PRIVATE not in "".join(capfd.readouterr())


@pytest.mark.parametrize(
    ("what", "entry_number", "message"),
    [
        ("path", 0, "path cannot be inspected"),
        ("source map", 0, "source map cannot be inspected"),
        ("output directory", 0, "output directory cannot be inspected"),
        ("path", 3, "source map entry 3: the mapped file cannot be read"),
    ],
)
def test_refuse_inside_withholds_private_path(tmp_path, what, entry_number, message):
    from kg_microbe_evidence.source_map import refuse_inside

    private_path = tmp_path / (PRIVATE * 40)
    with pytest.raises(SourceMapError) as exc:
        refuse_inside(private_path, {}, what, entry=entry_number)
    assert str(exc.value) == message
    assert PRIVATE not in "".join(traceback.format_exception(exc.value))


@pytest.mark.parametrize("case", ["missing", "bad-path", "hash"])
def test_map_library_raises_only_safe_errors(setup, tmp_path, case, monkeypatch):
    from kg_microbe_evidence import source_map as maps

    _, _, roots, path = setup
    article = tmp_path / PRIVATE
    article.write_text(BODY)
    row = entry("PMID:1", article, "text/plain")
    if case == "missing":
        path = tmp_path / (PRIVATE + ".json")
    elif case == "bad-path":
        row["path"] = str(tmp_path / (PRIVATE * 40))
    else:
        def fault(_):
            raise PermissionError(13, PRIVATE, str(article))
        monkeypatch.setattr(maps, "file_sha256", fault)
    if case != "missing":
        save(path, {"schema_version": 1, "entries": [row]})
    with pytest.raises(SourceMapError) as exc:
        load_source_map(path, roots)
    assert PRIVATE not in "".join(traceback.format_exception(exc.value))


@pytest.mark.parametrize("role", ["map", "selected", "unselected", "uncited", "map-link", "article-link"])
@pytest.mark.parametrize("suffix", ["tsv", "json", "md"])
def test_reports_protect_every_map_input_before_any_publication(habitat, tmp_path, capfd, role, suffix):
    root, files, path = habitat
    document = json.loads(path.read_text())
    out = tmp_path / PRIVATE
    out.mkdir()
    for ext in ("tsv", "json", "md"):
        (out / f"evidence_source_check_habitatmech.{ext}").write_text("previous")
    target = out / f"evidence_source_check_habitatmech.{suffix}"
    if role in ("map", "map-link"):
        save(target, document)
        path = target
        if role == "map-link":
            path = tmp_path / "link.json"
            path.symlink_to(target)
    else:
        target.write_bytes(files["notes"].read_bytes())
        article = target
        if role == "article-link":
            article = tmp_path / "link.txt"
            article.symlink_to(target)
        if role == "unselected":
            document["entries"][0]["selected"] = True
            document["entries"].append(entry("PMID:1", article, "text/markdown", selected=False))
        else:
            document["entries"][3 if role == "uncited" else 0].update(entry(
                "PMID:9" if role == "uncited" else "PMID:1", article, "text/markdown"))
        save(path, document)
    original = snapshot(out)
    assert source_check.main(command(root, path, out), matcher=FakeMatcher()) == 2
    assert PRIVATE not in "".join(capfd.readouterr())
    assert snapshot(out) == original


@pytest.mark.parametrize("role", ["map", "selected", "uncited", "unselected"])
@pytest.mark.parametrize("change", ["retarget", "unlink", "during_open"])
def test_protect_file_actually_read_through_changed_link(
    habitat, tmp_path, capfd, monkeypatch, role, change
):
    root, files, path = habitat
    out = tmp_path / PRIVATE
    out.mkdir()
    for ext in ("tsv", "json", "md"):
        (out / f"evidence_source_check_habitatmech.{ext}").write_text("previous")
    link = tmp_path / "active"
    if role == "map":
        source = path
        target = out / "evidence_source_check_habitatmech.json"
        path = link
    else:
        source = files["notes"]
        target = out / "evidence_source_check_habitatmech.md"
        document = json.loads(path.read_text())
        entries = document["entries"]
        if role == "unselected":
            entries[0]["selected"] = True
            entries.append(entry("PMID:1", source, "text/markdown", selected=False))
        entries[{"selected": 1, "uncited": 3, "unselected": -1}[role]]["path"] = str(link)
        save(path, document)

    original = source.read_bytes()
    target.write_bytes(original)
    before = snapshot(out)
    link.symlink_to(source if change == "during_open" else target)
    real_open = Path.open

    def redirect_only_while_opening(file, *args, **kwargs):
        if change != "during_open" or file != link:
            return real_open(file, *args, **kwargs)
        # Both pathname lookups see the safe copy. Only fstat sees the actual input.
        link.unlink()
        link.symlink_to(target)
        try:
            return real_open(file, *args, **kwargs)
        finally:
            link.unlink()
            link.symlink_to(source)

    matcher = FakeMatcher()

    def compare(jobs):
        result = matcher(jobs)
        if change != "during_open":
            link.unlink()
            if change == "retarget":
                link.symlink_to(source)
        return result

    monkeypatch.setattr(Path, "open", redirect_only_while_opening)
    assert source_check.main(command(root, path, out), matcher=compare) == 2
    assert len(matcher.calls) == 1
    assert PRIVATE not in "".join(capfd.readouterr())
    assert snapshot(out) == before
    assert source.read_bytes() == target.read_bytes() == original


def test_worker_refuses_a_different_file_with_identical_bytes(setup, installed, tmp_path):
    root, files, roots, path = setup
    loaded = load_source_map(path, roots)
    jobs = source_check.collect(root, ["data/*.yaml"], CONFIG, loaded).jobs
    job = next(job for job in jobs if job.path == str(files["jats"]))
    replacement = tmp_path / "copy"
    replacement.write_bytes(files["jats"].read_bytes())
    replacement.replace(files["jats"])
    completed = run_worker(installed, [job])
    assert completed.returncode == 2 and completed.stdout == ""
    assert completed.stderr == "source check worker: input line 1: the mapped file changed identity\n"


@pytest.mark.parametrize("hard", [True, False])
def test_private_report_link_is_refused_without_partial_publication(habitat, tmp_path, hard):
    root, files, path = habitat
    out = tmp_path / "out"
    out.mkdir()
    target = out / "evidence_source_check_habitatmech.md"
    if hard:
        target.hardlink_to(files["notes"])
    else:
        target.symlink_to(files["notes"])
    assert source_check.main(command(root, path, out), matcher=FakeMatcher()) == 2
    assert list(out.iterdir()) == [target]
    assert target.samefile(files["notes"]) and target.read_bytes() == NOTES


@pytest.mark.parametrize("case", [
    "schema-version", "entries", "invalid-first", "invalid-last", "same-path",
    "escaped", "selection", "digest", "ignored-object",
])
def test_duplicate_json_members_refused_before_any_file_check(setup, case, monkeypatch):
    from kg_microbe_evidence import source_map as maps

    _, files, roots, path = setup
    original = path.read_text()
    good = '"path": ' + json.dumps(str(files["jats"]))
    bad = '"path": ' + json.dumps(PRIVATE)
    before, after = {
        "schema-version": ("{", '{"schema_version": 1, '),
        "entries": ("{", '{"entries": [], '),
        "invalid-first": (good, f"{bad}, {good}"),
        "invalid-last": (good, f"{good}, {bad}"),
        "same-path": (good, f"{good}, {good}"),
        "escaped": (good, r'"p\u0061th": null, ' + good),
        "selection": (good, '"selected": false, "selected": true, ' + good),
        "digest": (good, '"sha256": null, ' + good),
        "ignored-object": ("{", '{"extra": [{"' + PRIVATE + '": 1, "' + PRIVATE + '": 2}], '),
    }[case]
    assert before in original
    path.write_text(original.replace(before, after, 1))

    def unexpected(*args):
        pytest.fail("a duplicate member must abort decoding before article access")

    monkeypatch.setattr(maps, "file_sha256", unexpected)
    with pytest.raises(SourceMapError, match="duplicate JSON member") as exc:
        load_source_map(path, roots)
    assert PRIVATE not in "".join(traceback.format_exception(exc.value))
