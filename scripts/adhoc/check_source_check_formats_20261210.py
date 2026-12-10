#!/usr/bin/env python3
"""Show how linkml-reference-validator 0.10.0 reads each media type in the source-map check, 2026-12-10.

Written for `python -m kg_microbe_evidence.source_check` (stacked on #1402).
CI's dev extra installs an older validator, so the worker tests there cannot
show what the pinned 0.10.0 does with each format. This script runs the same
worker, through the same isolated `uv run --with linkml-reference-validator==0.10.0`
environment the command uses, on synthetic files made in a temporary
directory: JATS XML, Markdown, plain text, HTML, a one-page PDF, a truncated
PDF, an archive with an unsupported media type, and XML declared as PDF.

    uv run python scripts/adhoc/check_source_check_formats_20261210.py

Inputs: none; every file is synthetic. Needs uv, and a uv cache or network
access that can supply the validator. Output: one JSON object on stdout with
the worker's header (validator, version, settings, the call per format) and,
for each case, the status and reason it returned.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

from kg_microbe_evidence import source_check
from kg_microbe_evidence.source_check import Job

BODY = "Gamma reduces delta in every synthetic culture."
JATS = (b'<?xml version="1.0"?><article><front><article-meta><abstract><p>Front matter epsilon '
        b"appears here.</p></abstract></article-meta></front><body><sec><p>" + BODY.encode()
        + b"</p></sec></body></article>")
NOTES = f"# Synthetic notes\n\n{BODY}\n".encode()
HTML = f"<!DOCTYPE html><html><body><nav>Menu</nav><article><p>{BODY}</p></article></body></html>".encode()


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


# Case name, file bytes, declared media type, quote.
CASES = [
    ("jats_body_quote", JATS, "application/xml", "Gamma reduces delta"),
    ("jats_absent_quote", JATS, "application/xml", "Zeta was absent"),
    ("jats_abstract_quote", JATS, "application/xml", "Front matter epsilon"),
    ("jats_bracketed_quote", JATS, "application/xml", "Gamma [strongly] reduces delta"),
    ("markdown", NOTES, "text/markdown", "Gamma reduces delta"),
    ("plain_text", NOTES, "text/plain", "Gamma reduces delta"),
    ("html_article", HTML, "text/html", "Gamma reduces delta"),
    ("html_navigation", HTML, "text/html", "Menu Gamma"),
    ("pdf", pdf(BODY), "application/pdf", "Gamma reduces delta"),
    ("pdf_truncated", b"%PDF-1.7 truncated", "application/pdf", "Gamma reduces delta"),
    ("unsupported_type", b"PK\x03\x04synthetic archive bytes", "application/epub+zip", "Gamma reduces delta"),
    ("xml_declared_as_pdf", JATS, "application/pdf", "Gamma reduces delta"),
]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="source-check-formats-") as directory:
        jobs = []
        for number, (_, data, media_type, quote) in enumerate(CASES):
            digest = hashlib.sha256(data).hexdigest()
            path = Path(directory) / digest
            path.write_bytes(data)
            jobs.append(Job(number, f"PMID:{number + 1}", quote, str(path), digest, media_type))
        run = source_check.uv_matcher("0.10.0")(jobs)
    results = {name: list(run.results[number]) for number, (name, *_) in enumerate(CASES)}
    json.dump({"worker": dict(run.validator), "results": results}, sys.stdout, indent=2, sort_keys=True)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
