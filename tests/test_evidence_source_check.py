"""Offline contrasts for the source-map comparison of quotes with privately held text.

Every fixture is a temporary file made here. The matcher is injected for the
tabulation and command tests; the worker tests run the validator the dev extra
installs, through the worker the command uses.
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from kg_microbe_evidence import EvidenceConfig, EvidenceError, source_check
from kg_microbe_evidence.source_check import TSV_COLUMNS, Job, SourceRun
from kg_microbe_evidence.source_map import SourceMapError, load_source_map, normalize_reference

ABSTRACT = "Alpha binds beta in synthetic cells."
CACHE = f"# PMID:1\n\n## Abstract\n\n{ABSTRACT}\n"
BODY = "Gamma reduces delta in every synthetic culture."
JATS = (b'<?xml version="1.0"?><article><front><article-meta><abstract><p>Front matter epsilon '
        b'appears here.</p></abstract></article-meta></front><body><sec><p>' + BODY.encode()
        + b"</p></sec></body></article>")
NOTES = f"# Synthetic notes\n\n{BODY}\n".encode()
EPUB = b"PK\x03\x04synthetic archive bytes"
HTML = f"<!DOCTYPE html><html><body><nav>Menu</nav><article><p>{BODY}</p></article></body></html>".encode()
CONFIG = EvidenceConfig("references_cache", reference_fields=("reference",), snippet_fields=("snippet",))
LEDGER = "record\treference\tverdict\tquote_sha256\tissue\n"
LABEL = "label-a"
# Each evidence item, the gate's verdict, and what the injected matcher answers.
ITEMS = [
    ({"reference": "PMID:1", "snippet": "Alpha binds beta"}, "OK", ("match", "match")),
    ({"reference": "PMID:1", "snippet": "Zeta was absent"}, "SNIPPET_NOT_IN_SOURCE", ("no_match", "part_not_found")),
    ({"reference": "doi:10.1/AB", "snippet": "Gamma reduces delta"}, "MISSING_CACHE", ("match", "match")),
    ({"reference": "PMID:2", "snippet": "Eta binds theta"}, "MISSING_CACHE", ("not_compared", "unsupported_format")),
    ({"reference": "PMID:3", "snippet": "Iota binds kappa"}, "MISSING_CACHE", None),
    ({"reference": "PMID:1"}, "NO_QUOTE", None),
]
ANSWERS = {item["snippet"]: answer for item, _, answer in ITEMS if answer}


def pdf(text: str) -> bytes:
    """A one-page PDF drawing `text` in a standard font, with a correct cross-reference table."""
    stream = f"BT /F1 12 Tf 72 712 Td ({text}) Tj ET".encode()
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
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    return bytes(out)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def mech(root: Path, record: str = "data/r.yaml") -> Path:
    (root / "references_cache").mkdir(parents=True)
    (root / "references_cache/PMID_1.md").write_text(CACHE)
    (root / record).parent.mkdir(parents=True)
    (root / record).write_text(yaml.safe_dump({"id": "R1", "evidence": [item for item, _, _ in ITEMS]}))
    return root


def store(directory: Path) -> dict[str, Path]:
    """Content-addressed files with no extension, as a private store might keep them."""
    directory.mkdir(parents=True)
    files = {}
    for name, data in (("jats", JATS), ("notes", NOTES), ("epub", EPUB), ("html", HTML), ("pdf", pdf(BODY)),
                       ("broken", b"%PDF-1.7 truncated")):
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
    ]}


def save(path: Path, document: dict) -> Path:
    path.write_text(json.dumps(document))
    return path


class FakeMatcher:
    """Answers by raw quote and keeps what it was handed."""

    def __init__(self, answers=ANSWERS):
        self.answers, self.calls = answers, []

    def __call__(self, jobs):
        self.calls.append(list(jobs))
        return SourceRun({"validator": "linkml-reference-validator", "version": "fake"},
                         {job.id: self.answers[job.quote] for job in jobs}, {})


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


def test_a_valid_map_loads_and_names_keys_it_does_not_read(setup):
    _, files, roots, path = setup
    document = json.loads(path.read_text())
    document["exporter"] = "synthetic"
    document["entries"][0]["note"] = "synthetic"
    loaded = load_source_map(save(path, document), roots)
    assert sorted(loaded.entries) == ["DOI:10.1/ab", "PMID:1", "PMID:2", "PMID:9"]
    assert loaded.entries["PMID:1"].path == files["jats"]
    assert loaded.entry_count == 4
    assert loaded.unread_keys == ("entries[].note", "exporter")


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
    assert loaded.entry_count == 5


# Selection and tabulation, with an injected matcher.

def test_every_class_has_its_own_count(setup):
    root, files, roots, path = setup
    matcher = FakeMatcher()
    report, jobs, scope = source_check.collect(root, ["data/*.yaml"], CONFIG, load_source_map(path, roots))
    assert [row["verdict"] for row in report["results"]] == [verdict for _, verdict, _ in ITEMS]
    summary = source_check.check(report, jobs, scope, load_source_map(path, roots), matcher)
    (handed,) = matcher.calls
    assert [(job.id, job.reference, job.quote) for job in handed] == [
        (0, "PMID:1", "Alpha binds beta"), (1, "PMID:1", "Zeta was absent"),
        (2, "DOI:10.1/ab", "Gamma reduces delta"), (3, "PMID:2", "Eta binds theta")]
    assert {(job.path, job.sha256) for job in handed[:2]} == {(str(files["jats"]), sha(JATS))}
    assert summary["evidence_items"] == 6
    assert summary["items"] == {"without_quote": 1, "quote_bearing": 5, "reference_not_in_source_map": 1,
                                "compared": {"match": 2, "no_match": 1, "not_compared": 1}}
    assert summary["no_match_reasons"] == {"part_not_found": 1}
    assert summary["not_compared_reasons"] == {"unsupported_format": 1}
    assert summary["by_gate_verdict"]["OK"] == {"match": 1, "no_match": 0, "not_compared": 0}
    assert summary["by_gate_verdict"]["MISSING_CACHE"] == {"match": 1, "no_match": 0, "not_compared": 1}
    assert [row["private_verdict"] for row in summary["rows"]] == ["match", "no_match", "match", "not_compared"]
    assert [row["source_sha256"] for row in summary["rows"]] == [sha(JATS), sha(JATS), sha(NOTES), sha(EPUB)]


def test_a_mapped_reference_no_item_cites_is_reported(setup):
    root, _, roots, path = setup
    loaded = load_source_map(path, roots)
    summary = source_check.check(*source_check.collect(root, ["data/*.yaml"], CONFIG, loaded), loaded,
                                 FakeMatcher())
    assert summary["source_map"]["references_cited_by_no_quote_bearing_item"] == ["PMID:9"]
    assert summary["source_map"]["references_cited_by_a_quote_bearing_item"] == 3
    assert [source["reference"] for source in summary["sources"]] == ["DOI:10.1/ab", "PMID:1", "PMID:2"]


def test_items_citing_unmapped_references_are_skipped_and_counted(setup):
    root, files, roots, path = setup
    loaded = load_source_map(save(path, {"schema_version": 1,
                                         "entries": [entry("PMID:9", files["notes"], "text/markdown")]}), roots)
    summary = source_check.check(*source_check.collect(root, ["data/*.yaml"], CONFIG, loaded), loaded, never)
    assert summary["items"] == {"without_quote": 1, "quote_bearing": 5, "reference_not_in_source_map": 5,
                                "compared": {"match": 0, "no_match": 0, "not_compared": 0}}
    assert summary["rows"] == []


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
        source_check.check(*source_check.collect(root, ["data/*.yaml"], CONFIG, loaded), loaded, partial)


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


def test_worker_runs_in_the_replay_harness_environment():
    command = source_check.worker_command("0.10.0", None, source_check.WORKER)
    assert command[:4] == ["uv", "run", "--isolated", "--no-project"]
    assert command[command.index("--with") + 1] == "linkml-reference-validator==0.10.0"
    assert command[-4:] == ["python", "-I", str(source_check.WORKER), "0.10.0"]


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


def test_worker_reads_each_format_with_the_validators_own_code(tmp_path, installed):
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
    ]
    completed = run_worker(installed, jobs)
    assert completed.returncode == 0, completed.stderr
    run = source_check.parse_worker_output(completed.stdout, jobs, installed)
    assert run.results == {
        0: ("match", "match"),
        1: ("no_match", "part_not_found"),
        2: ("match", "match"),
        3: ("not_compared", "unsupported_format"),
        4: ("not_compared", "media_type_mismatch"),
        5: ("match", "match"),
        6: ("match", "match"),
        7: ("match", "match"),
        8: ("not_compared", run.results[8][1]),
    }
    assert run.results[8][1] in {"no_text_extracted", "extraction_failed"}
    assert run.validator["calls"]["xml"] == "XMLExtractor.extract"
    assert run.validator["distributions"]["linkml-reference-validator"] == installed
    for word in ("Gamma", "Zeta", "epsilon", "Synthetic"):
        assert word not in completed.stdout


def test_worker_reads_jats_body_and_tables_not_front_matter(tmp_path, installed):
    if installed != "0.10.0":
        pytest.skip(f"front-matter scope is asserted for 0.10.0; {installed} is installed")
    files = store(tmp_path / "store")
    jobs = [Job(0, "PMID:1", "Front matter epsilon", str(files["jats"]), sha(JATS), "application/xml")]
    completed = run_worker(installed, jobs)
    assert source_check.parse_worker_output(completed.stdout, jobs, installed).results == {
        0: ("no_match", "part_not_found")}


def test_worker_stops_when_a_file_changed_after_the_map_was_read(tmp_path, installed):
    files = store(tmp_path / "store")
    completed = run_worker(installed, [Job(0, "PMID:1", "Gamma reduces delta", str(files["jats"]), sha(NOTES),
                                           "application/xml")])
    assert completed.returncode == 2 and completed.stdout == ""
    assert "no longer has the sha256" in completed.stderr


def test_worker_names_an_unexpected_error_by_its_class_only(monkeypatch, capsys):
    from kg_microbe_evidence import source_check_worker

    def explode(expected_version, lines):
        raise RuntimeError("Omicron binds sigma")

    monkeypatch.setattr(source_check_worker, "run", explode)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert source_check_worker.main(["0.10.0"]) == 2
    out, err = capsys.readouterr()
    assert err == "source check worker: unexpected RuntimeError; its message is withheld\n"
    assert "Omicron" not in out + err


def test_a_worker_failure_is_reported_under_the_source_checks_name(monkeypatch):
    refusal = "source check worker: unexpected RuntimeError; its message is withheld"
    script = f"import sys; print({refusal!r}, file=sys.stderr); sys.exit(2)"
    monkeypatch.setattr(source_check, "worker_command", lambda *args: [sys.executable, "-I", "-c", script])
    with pytest.raises(EvidenceError) as raised:
        source_check.uv_matcher("0.10.0")([Job(0, "PMID:1", "q", "/x", "0" * 64, "text/plain")])
    assert str(raised.value) == f"source check worker exited 2: {refusal}"


def test_worker_refuses_a_different_validator_version(tmp_path, installed):
    files = store(tmp_path / "store")
    completed = run_worker("0.0.0", [Job(0, "PMID:1", "q", str(files["notes"]), sha(NOTES), "text/plain")])
    assert completed.returncode == 2 and completed.stdout == ""
    assert "expected 0.0.0" in completed.stderr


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
    monkeypatch.setattr(source_check, "claw_root", lambda: tmp_path / "claw")
    files = store(tmp_path / "store")
    return root, files, save(tmp_path / "map.json", source_map(files))


def command(root: Path, path: Path, out: Path, mech: str = "habitatmech") -> list[str]:
    return ["--mech", mech, "--root", str(root), "--source-map", str(path), "--output-dir", str(out)]


def test_cli_writes_counts_and_hashes_and_no_text(habitat, tmp_path, capsys):
    root, _, path = habitat
    out = tmp_path / "out"
    assert source_check.main(command(root, path, out), matcher=FakeMatcher()) == 0
    summary = json.loads((out / "evidence_source_check_habitatmech.json").read_text())
    assert summary["revision"] == git(root, "rev-parse", "HEAD")
    assert summary["items"]["compared"] == {"match": 2, "no_match": 1, "not_compared": 1}
    rows = (out / "evidence_source_check_habitatmech.tsv").read_text().splitlines()
    assert rows[0].split("\t") == list(TSV_COLUMNS) and len(rows) == 5
    markdown = (out / "evidence_source_check_habitatmech.md").read_text()
    assert "| Reference not in the source map: left out, unverified | 1 |" in markdown
    written = "".join(file.read_text() for file in out.iterdir()) + capsys.readouterr().out
    for text in ("Alpha", "Zeta", "Gamma", "Eta binds", "synthetic culture"):
        assert text not in written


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


def test_cli_refuses_a_worker_timeout_that_is_not_positive(habitat, tmp_path, capsys):
    root, _, path = habitat
    out = tmp_path / "out"
    assert source_check.main([*command(root, path, out), "--worker-timeout", "0"], matcher=never) == 2
    assert "--worker-timeout must be a positive" in capsys.readouterr().err
    assert not out.exists()


def test_cli_refuses_a_mech_without_the_gate(habitat, tmp_path, capsys):
    root, _, path = habitat
    assert source_check.main(command(root, path, tmp_path / "o", "traitmech"), matcher=never) == 2
    assert "not enabled" in capsys.readouterr().err
