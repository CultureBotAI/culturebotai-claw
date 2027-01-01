"""Match quotes against mapped article files with linkml-reference-validator.

`kg_microbe_evidence.source_check` runs this as `python -I source_check_worker.py
VERSION` inside the same isolated environment as the replay worker: only the
validator is installed there, never claw. Each stdin line is one JSON job,
`{"id", "reference", "quote", "path", "sha256", "media_type"}`. Jobs from
a validated map also carry the opened file's `identity` (device and inode).
The worker checks it on the stream it reads and keeps it private. Stdout carries
a header naming the installed validator, its matching settings, the call used
per format and the least text worth comparing with, then one
`{"id", "status", "reason", "sha256", "characters"}` line per job, with
`status` one of `match`, `no_match` and `not_compared` and `characters` the
length of the text the reader returned. Neither quotes nor article text are
echoed.

Nothing a library writes reaches the caller. Run as a script, the worker first
disables logging, ignores warnings and points descriptors 1 and 2 at the null
device; its JSON lines and its one-line refusal go to duplicates of the
original two descriptors, and the refusal always starts with `PREFIX`. A
reader's log line can quote the file it read (the validator's PDF reader logs
raw content-stream bytes), and the caller shows only lines carrying that
prefix and matching a fixed refusal format.

A file is read once per run. Its bytes are hashed, and if the hash is no
longer the one in the map the run stops. The same bytes then go to the
validator's own readers, picked from the declared media type with the
validator's `etl.acquire.resolve_format` (mapped files are usually stored under
hash names without a suffix, so the name cannot decide):

- `xml` (`application/xml`, `text/xml`): the registered XML extractor,
  `XMLExtractor.extract`, which the validator's PMC and Europe PMC full-text
  providers call on JATS. It yields the article body and tables and leaves out
  the front matter, so title and abstract wording is absent from its text.
- `html` (`text/html`): `HTMLExtractor().extract_full_text`, the call the
  validator's full-text fetcher makes on a downloaded page. It returns the
  publisher's article-body container if the page has one, else the whole
  `article` or `main` element, and only when that region has a research
  section or is a body container of two or more paragraphs. Navigation,
  header, footer, aside, abstract and bibliography are removed; other blocks
  inside the region, a cited-by box for instance, stay. A page with no such
  region gives nothing. A validator without that method (0.2.1, say) gives
  `no_full_text_reader`.
- `pdf` (`application/pdf`): `PDFExtractor(backend=config.pdf_backend).extract`,
  the call `FileSource.fetch` makes for a local PDF: all text drawn on every
  page, running heads, footers and stamps included.
- `text` (`text/plain`), and `text/markdown`, absent from the validator's
  media-type table: the bytes decoded as UTF-8 and used unchanged, markup
  included, which is what `FileSource.fetch` does with a local text or
  Markdown file. The validator registers no extractor for text.

Other media types, figures among them, come back `not_compared` with
`unsupported_format`. The same status, with its own reason, covers bytes the
validator's `sniff_format` recognises as some other format
(`media_type_mismatch`), an extractor returning nothing (`no_text_extracted`)
or raising (`extraction_failed`), bytes that are not UTF-8 (`not_utf8`), and
text shorter than `MIN_TEXT_CHARACTERS` (`too_little_text`), which is a stamp
or a cover page rather than an article. So does a quote the validator rejects
before comparing it with any text (`BEFORE_COMPARING`: nothing left once
brackets are removed, or too short or too long under its settings). None of
these counts as a match or as a wrong quote.

Matching is `SupportingTextValidator.find_text_in_reference` under a default
`ReferenceValidationConfig()`. Reason codes, the network block and the record
of installed distributions come from `replay_worker.py`, loaded by path from
this directory (under `-I` the directory is not importable), so the two
workers cannot diverge. The network is blocked before the validator is
imported, and the header reports the Python version and the approved reader and matcher
distribution versions.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import os
import platform
import re
import sys
import warnings
from importlib.metadata import version
from pathlib import Path
from types import ModuleType
from typing import Any, TextIO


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

# The start of every line the worker itself writes to stderr; the caller shows
# no other line.
PREFIX = "source check worker: "
# The call that reads each format, as reported in the header.
CALLS = {
    "xml": "XMLExtractor.extract",
    "html": "HTMLExtractor.extract_full_text",
    "pdf": "PDFExtractor.extract",
    "text": "UTF-8 text as is, as FileSource.fetch reads it",
}
# Less extracted text than this is a stamp, a cover page or an error page,
# not an article, so nothing is compared with it (`too_little_text`).
MIN_TEXT_CHARACTERS = 200
# Reason codes for a quote the validator rejects before comparing it with any
# text: a no-match there says nothing about the source.
BEFORE_COMPARING = frozenset({"no_quoted_text", "too_short", "too_long", "part_too_long", "no_source_text"})
# The validator's own content type for full text of each format.
CONTENT_TYPES = {"xml": "full_text_xml", "html": "full_text_html", "pdf": "full_text_pdf", "text": "full_text"}
# Read as FileSource reads a local .md file; absent from the validator's media-type table.
TEXT_MEDIA_TYPES = frozenset({"text/markdown"})
FIELDS = ("id", "reference", "quote", "path", "sha256", "media_type")


# XML 1.0 NameStartChar and NameChar, excluding the namespace separator.
# Match only the opening name. Do not parse or expand an internal subset.
_NCNAME_START = (
    r"A-Z_a-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u037d\u037f-\u1fff"
    r"\u200c-\u200d\u2070-\u218f\u2c00-\u2fef\u3001-\ud7ff\uf900-\ufdcf"
    r"\ufdf0-\ufffd\U00010000-\U000effff"
)
_PREFIX = rf"[{_NCNAME_START}][{_NCNAME_START}0-9.\u00b7\u0300-\u036f\u203f-\u2040-]*"
_ARTICLE_NAME = rf"(?:{_PREFIX}:)?(?:article|pmc-articleset)"
_XML_MISC = r"<!--.*?-->|<\?.*?\?>"
_XML_GAP = rf"\s*(?:(?>{_XML_MISC})\s*)*"
# A stale doctype can name a different root. Skip one declaration lexically:
# quoted literals may contain '>', and comments or literals may contain ']>'.
# Never fetch a DTD or expand entities just to locate the first element.
_DOCTYPE = (
    r"""<!DOCTYPE\s+(?:"[^"]*"|'[^']*'|[^"'\[>])*+"""
    rf"""(?:\[(?:{_XML_MISC}|"[^"]*"|'[^']*'|[^"'\]])*+\]\s*)?>"""
)
_ARTICLE_XML = re.compile(
    rf"\ufeff?{_XML_GAP}"
    rf"(?:<!DOCTYPE\s+{_ARTICLE_NAME}(?=[\s>\[])|(?:{_DOCTYPE}{_XML_GAP})?<{_ARTICLE_NAME}(?=[\s/>]))",
    re.DOTALL | re.ASCII,
)


# The worker protocol and the public report share this allowlist. In
# particular, an installed package name or a reader message is not a field.
DISTRIBUTIONS = (shared.DISTRIBUTION, "pyyaml", "pypdf", "lxml", "beautifulsoup4")
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)+(?:[abr]c?[0-9]+|\.post[0-9]+)?")
REASONS = {
    "match": {"match"},
    "no_match": {"other", *(code for _, code in shared.REASONS if code not in BEFORE_COMPARING)},
    "not_compared": BEFORE_COMPARING | {"unsupported_format", "media_type_mismatch", "no_full_text_reader",
                                        "not_utf8", "extraction_failed", "no_text_extracted", "too_little_text"},
}


def public_header(header: dict[str, Any]) -> dict[str, Any]:
    """Project only known metadata, including the nested dictionaries."""
    result: dict[str, Any] = {}
    if header.get("validator") == shared.DISTRIBUTION:
        result["validator"] = shared.DISTRIBUTION
    for key in ("version", "python"):
        value = header.get(key)
        if isinstance(value, str) and VERSION.fullmatch(value):
            result[key] = value
    if header.get("python_implementation") in ("CPython", "PyPy"):
        result["python_implementation"] = header["python_implementation"]
    if header.get("min_text_characters") == MIN_TEXT_CHARACTERS:
        result["min_text_characters"] = MIN_TEXT_CHARACTERS
    if "calls" in header:
        result["calls"] = {k: v for k, v in CALLS.items() if header["calls"].get(k) == v}
    if "distributions" in header:
        result["distributions"] = {
            k: value for k in DISTRIBUTIONS
            if isinstance(value := header["distributions"].get(k), str) and VERSION.fullmatch(value)
        }
    if "settings" in header:
        settings = header["settings"]
        kept = {k: settings[k] for k in shared.MATCH_SETTINGS if type(settings.get(k)) is int}
        if settings.get("literal_bracket_patterns") == []:
            kept["literal_bracket_patterns"] = []
        if settings.get("pdf_backend") in ("pypdf", "pdfplumber", "pymupdf"):
            kept["pdf_backend"] = settings["pdf_backend"]
        result["settings"] = kept
    return result


def read_text(data: bytes, media_type: str, api: Any) -> tuple[str | None, str, str, int]:
    """The validator's text for one file.

    Returns (text or None, content type, reason when None, characters the
    reader returned).
    """
    base = media_type.split(";", 1)[0].strip().lower()
    fmt = "text" if base in TEXT_MEDIA_TYPES else api.resolve_format(base, None, None)
    if fmt not in CALLS:
        return None, "", "unsupported_format", 0
    sniffed = api.sniff_format(data)
    if sniffed is not None and sniffed != fmt:
        return None, "", "media_type_mismatch", 0
    try:
        if fmt == "text":
            text = data.decode("utf-8")
            # The sniffer can miss declaration-free JATS. Never compare its
            # abstract as body text, even when the file is labelled as prose.
            if _ARTICLE_XML.match(text):
                return None, "", "media_type_mismatch", 0
        elif fmt == "pdf":
            text = api.PDFExtractor(backend=api.config.pdf_backend).extract(data)
        elif fmt == "html":
            full_text = getattr(api.HTMLExtractor(), "extract_full_text", None)
            if full_text is None:
                return None, "", "no_full_text_reader", 0
            text = full_text(data)
        else:
            extractor = api.ExtractorRegistry.get(fmt)
            if extractor is None:
                return None, "", "unsupported_format", 0
            text = extractor.extract(data, content_type=base)
    except UnicodeDecodeError:
        return None, "", "not_utf8", 0
    except Exception:  # the extractor's own failure; its message may quote the file
        return None, "", "extraction_failed", 0
    if not isinstance(text, str) or not text.strip():
        return None, "", "no_text_extracted", 0
    if len(text) < MIN_TEXT_CHARACTERS:
        return None, "", "too_little_text", len(text)
    return text, CONTENT_TYPES[fmt], "", len(text)


def outcome(found: bool, message: str | None) -> tuple[str, str]:
    """(status, reason) for one answer of the matcher."""
    code = shared.reason(found, message)
    if found:
        return "match", code
    return ("not_compared" if code in BEFORE_COMPARING else "no_match"), code


class Validator:
    """The validator's loaders and matcher, imported once."""

    def __init__(self) -> None:
        from linkml_reference_validator.etl.acquire import resolve_format, sniff_format
        from linkml_reference_validator.etl.extract import ExtractorRegistry
        from linkml_reference_validator.etl.extract.html import HTMLExtractor
        from linkml_reference_validator.etl.extract.pdf import PDFExtractor
        from linkml_reference_validator.models import ReferenceContent, ReferenceValidationConfig
        from linkml_reference_validator.validation.supporting_text_validator import (
            SupportingTextValidator,
        )

        self.resolve_format, self.sniff_format = resolve_format, sniff_format
        self.ExtractorRegistry, self.PDFExtractor = ExtractorRegistry, PDFExtractor
        self.HTMLExtractor = HTMLExtractor
        self.ReferenceContent = ReferenceContent
        self.config = ReferenceValidationConfig()
        self.matcher = SupportingTextValidator(self.config)


def run(expected_version: str, lines: list[str]) -> list[dict[str, Any]]:
    installed = version(shared.DISTRIBUTION)
    if installed != expected_version:
        raise WorkerError(f"{shared.DISTRIBUTION} {installed} is installed; expected {expected_version}")
    shared.block_network()
    api = Validator()
    calls = CALLS.copy()
    if not callable(getattr(api.HTMLExtractor, "extract_full_text", None)):
        del calls["html"]
    settings = {name: getattr(api.config, name, None) for name in (*shared.MATCH_SETTINGS, "pdf_backend")}
    output: list[dict[str, Any]] = [
        public_header({"validator": shared.DISTRIBUTION, "version": installed, "settings": settings, "calls": calls,
         "min_text_characters": MIN_TEXT_CHARACTERS,
         "python": platform.python_version(), "python_implementation": platform.python_implementation(),
         "distributions": shared.installed_distributions()})]
    seen: set[int] = set()
    texts: dict[tuple[str, str, str], tuple[str | None, str, str, int]] = {}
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
                with Path(path).open("rb") as stream:
                    # A symlink can be rebound to a byte-identical copy after map validation.
                    info = os.fstat(stream.fileno())
                    if job.get("identity") is not None and job["identity"] != [info.st_dev, info.st_ino]:
                        raise WorkerError(f"input line {number}: the mapped file changed identity")
                    data = stream.read()
            except OSError as exc:
                raise WorkerError(f"input line {number}: the mapped file cannot be read") from exc
            if hashlib.sha256(data).hexdigest() != sha256:
                raise WorkerError(f"input line {number}: the mapped file no longer has the sha256 the map records")
            texts[key] = read_text(data, media_type, api)
        text, content_type, why, characters = texts[key]
        if text is None:
            status, code = "not_compared", why
        else:
            match = api.matcher.find_text_in_reference(
                quote, api.ReferenceContent(reference_id=reference, content=text, content_type=content_type))
            status, code = outcome(bool(match.found), match.error_message)
        output.append({"id": identifier, "status": status, "reason": code, "sha256": sha256,
                       "characters": characters})
    return output


def own_streams() -> tuple[TextIO, TextIO]:
    """Keep every library's output away from the caller; return the worker's own stdout and stderr.

    Logging is disabled and warnings are ignored, and descriptors 1 and 2 (and
    so `sys.stdout` and `sys.stderr`) are pointed at the null device, which
    also silences native code. The streams returned write to duplicates of the
    original descriptors, and only the worker writes to them.
    """
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    sys.stdout.flush()
    sys.stderr.flush()
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    err = os.fdopen(os.dup(2), "w", encoding="utf-8")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)
    os.close(null)
    return out, err


# A prefix is not evidence that an arbitrary line is safe to print. This
# grammar is shared with the caller. No free-text component is permitted.
_REFUSAL = re.compile(
    r"input line [0-9]+(?: is not a source check job|: the mapped file "
    r"(?:cannot be read|changed identity|no longer has the sha256 the map records))"
    r"|linkml-reference-validator [0-9]+(?:\.[0-9]+)+ is installed; expected [0-9]+(?:\.[0-9]+)+"
)


def safe_refusal(message: str) -> bool:
    return _REFUSAL.fullmatch(message) is not None


def main(argv: list[str] | None = None, *, out: TextIO | None = None, err: TextIO | None = None) -> int:
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(f"{PREFIX}usage: source_check_worker.py EXPECTED_VERSION < jobs.jsonl", file=err)
        return 2
    try:
        output = run(args[0], sys.stdin.read().splitlines())
    except WorkerError as exc:
        refusal = str(exc) if safe_refusal(str(exc)) else "worker refused the input"
        print(f"{PREFIX}{refusal}", file=err)
        return 2
    except Exception as exc:
        # Even a dynamically constructed exception class can contain input.
        kind = "RuntimeError" if type(exc) is RuntimeError else "failure"
        print(f"{PREFIX}unexpected {kind}; its message is withheld", file=err)
        return 2
    out.write("".join(json.dumps(row, sort_keys=True) + "\n" for row in output))
    return 0


if __name__ == "__main__":
    streams = own_streams()
    try:
        status = main(out=streams[0], err=streams[1])
    finally:
        for stream in streams:
            stream.flush()
    raise SystemExit(status)
