"""Match quotes against mapped article files with linkml-reference-validator.

`kg_microbe_evidence.source_check` runs this as `python -I source_check_worker.py
VERSION` inside the same isolated environment as the replay worker: only the
validator is installed there, never claw. Each stdin line is one JSON job,
`{"id", "reference", "quote", "path", "sha256", "media_type"}`. Stdout carries
a header naming the installed validator, its matching settings and the call
used per format, then one `{"id", "status", "reason", "sha256", "characters"}`
line per job, with `status` one of `match`, `no_match` and `not_compared`.
Neither quotes nor article text are echoed.

A file is read once per run. Its bytes are hashed first, and if the hash is no
longer the one in the map the run stops. The same bytes then go to the
validator's own readers, picked from the declared media type with the
validator's `etl.acquire.resolve_format` (mapped files are usually stored under
hash names without a suffix, so the name cannot decide):

- `xml` (`application/xml`, `text/xml`): the registered XML extractor,
  `XMLExtractor.extract`, which the validator's PMC and Europe PMC full-text
  providers call on JATS. It yields the article body and tables and leaves out
  the front matter, so title and abstract wording is absent from its text.
- `html` (`text/html`): the registered HTML extractor, `HTMLExtractor.extract`.
- `pdf` (`application/pdf`): `PDFExtractor(backend=config.pdf_backend).extract`,
  the call `FileSource.fetch` makes for a local PDF.
- `text` (`text/plain`), and `text/markdown`, absent from the validator's
  media-type table: the bytes decoded as UTF-8 and used unchanged, which is
  what `FileSource.fetch` does with a local text or Markdown file. The
  validator registers no extractor for text.

Other media types, figures among them, come back `not_compared` with
`unsupported_format`. The same status, with its own reason, covers bytes the
validator's `sniff_format` recognises as some other format
(`media_type_mismatch`), an extractor returning nothing (`no_text_extracted`)
or raising (`extraction_failed`), and bytes that are not UTF-8 (`not_utf8`).
None of these counts as a match or as a wrong quote.

Matching is `SupportingTextValidator.find_text_in_reference` under a default
`ReferenceValidationConfig()`. Reason codes, the network block and the record
of installed distributions come from `replay_worker.py`, loaded by path from
this directory (under `-I` the directory is not importable), so the two
workers cannot diverge. The network is blocked before the validator is
imported, and the header names the Python version and every distribution on
the import path.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import platform
import sys
from importlib.metadata import version
from pathlib import Path
from types import ModuleType
from typing import Any


def _replay_worker() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "evidence_replay_worker", Path(__file__).with_name("replay_worker.py"))
    if spec is None or spec.loader is None:
        raise ImportError("replay_worker.py is missing beside the source check worker")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shared = _replay_worker()
WorkerError = shared.WorkerError

# The call that reads each format, as reported in the header.
CALLS = {
    "xml": "XMLExtractor.extract",
    "html": "HTMLExtractor.extract",
    "pdf": "PDFExtractor.extract",
    "text": "UTF-8 text as is, as FileSource.fetch reads it",
}
# The validator's own content type for full text of each format.
CONTENT_TYPES = {"xml": "full_text_xml", "html": "full_text_html", "pdf": "full_text_pdf", "text": "full_text"}
# Read as FileSource reads a local .md file; absent from the validator's media-type table.
TEXT_MEDIA_TYPES = frozenset({"text/markdown"})
FIELDS = ("id", "reference", "quote", "path", "sha256", "media_type")


def read_text(data: bytes, media_type: str, api: Any) -> tuple[str | None, str, str]:
    """The validator's text for one file: (text or None, content type, reason when None)."""
    base = media_type.split(";", 1)[0].strip().lower()
    fmt = "text" if base in TEXT_MEDIA_TYPES else api.resolve_format(base, None, None)
    if fmt not in CALLS:
        return None, "", "unsupported_format"
    sniffed = api.sniff_format(data)
    if sniffed is not None and sniffed != fmt:
        return None, "", "media_type_mismatch"
    try:
        if fmt == "text":
            text = data.decode("utf-8")
        elif fmt == "pdf":
            text = api.PDFExtractor(backend=api.config.pdf_backend).extract(data)
        else:
            extractor = api.ExtractorRegistry.get(fmt)
            if extractor is None:
                return None, "", "unsupported_format"
            text = extractor.extract(data, content_type=base)
    except UnicodeDecodeError:
        return None, "", "not_utf8"
    except Exception:  # the extractor's own failure; its message may quote the file
        return None, "", "extraction_failed"
    if not isinstance(text, str) or not text.strip():
        return None, "", "no_text_extracted"
    return text, CONTENT_TYPES[fmt], ""


class Validator:
    """The validator's loaders and matcher, imported once."""

    def __init__(self) -> None:
        from linkml_reference_validator.etl.acquire import resolve_format, sniff_format
        from linkml_reference_validator.etl.extract import ExtractorRegistry
        from linkml_reference_validator.etl.extract.pdf import PDFExtractor
        from linkml_reference_validator.models import ReferenceContent, ReferenceValidationConfig
        from linkml_reference_validator.validation.supporting_text_validator import (
            SupportingTextValidator,
        )

        self.resolve_format, self.sniff_format = resolve_format, sniff_format
        self.ExtractorRegistry, self.PDFExtractor = ExtractorRegistry, PDFExtractor
        self.ReferenceContent = ReferenceContent
        self.config = ReferenceValidationConfig()
        self.matcher = SupportingTextValidator(self.config)


def run(expected_version: str, lines: list[str]) -> list[dict[str, Any]]:
    installed = version(shared.DISTRIBUTION)
    if installed != expected_version:
        raise WorkerError(f"{shared.DISTRIBUTION} {installed} is installed; expected {expected_version}")
    shared.block_network()
    api = Validator()
    settings = {name: getattr(api.config, name, None) for name in (*shared.MATCH_SETTINGS, "pdf_backend")}
    output: list[dict[str, Any]] = [
        {"validator": shared.DISTRIBUTION, "version": installed, "settings": settings, "calls": CALLS,
         "python": platform.python_version(), "python_implementation": platform.python_implementation(),
         "distributions": shared.installed_distributions()}]
    seen: set[int] = set()
    texts: dict[tuple[str, str, str], tuple[str | None, str, str]] = {}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            job = json.loads(line)
            values = [job[field] for field in FIELDS]
        except (ValueError, KeyError, TypeError) as exc:
            raise WorkerError(f"input line {number} is not a source check job") from exc
        identifier, reference, quote, path, sha256, media_type = values
        if (not isinstance(identifier, int) or identifier in seen
                or not all(isinstance(value, str) for value in values[1:])):
            raise WorkerError(f"input line {number} is not a source check job")
        seen.add(identifier)
        key = (path, sha256, media_type)
        if key not in texts:
            try:
                data = Path(path).read_bytes()
            except OSError as exc:
                raise WorkerError(f"input line {number}: the mapped file cannot be read") from exc
            if hashlib.sha256(data).hexdigest() != sha256:
                raise WorkerError(f"input line {number}: the mapped file no longer has the sha256 the map records")
            texts[key] = read_text(data, media_type, api)
        text, content_type, why = texts[key]
        if text is None:
            row = {"status": "not_compared", "reason": why}
        else:
            match = api.matcher.find_text_in_reference(
                quote, api.ReferenceContent(reference_id=reference, content=text, content_type=content_type))
            found = bool(match.found)
            row = {"status": "match" if found else "no_match", "reason": shared.reason(found, match.error_message)}
        output.append({"id": identifier, **row, "sha256": sha256, "characters": len(text or "")})
    return output


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: source_check_worker.py EXPECTED_VERSION < jobs.jsonl", file=sys.stderr)
        return 2
    try:
        output = run(args[0], sys.stdin.read().splitlines())
    except WorkerError as exc:
        print(f"source check worker: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        # The message or traceback of an error from the validator or a reader
        # could quote the article or the quote, so only the class is named.
        print(f"source check worker: unexpected {type(exc).__name__}; its message is withheld",
              file=sys.stderr)
        return 2
    sys.stdout.write("".join(json.dumps(row, sort_keys=True) + "\n" for row in output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
