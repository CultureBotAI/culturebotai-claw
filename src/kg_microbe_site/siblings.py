"""Report sibling links in built HTML and TaxonMech's compressed detail pages."""

from __future__ import annotations

import gzip
import html
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit
from zlib import error as ZlibError

import ijson

_HOST = "culturebotai.github.io"
# Scan generated anchors without constructing a DOM for each of the taxon records.
_LINK = re.compile(
    r"""<!--.*?-->|<(script|style)\b.*?</\1\s*>|"""
    r"""<a(?:rea)?\s+(?:[^>]*?\s)?href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.I | re.S,
)


def routes() -> dict[str, dict]:
    sites = json.loads(Path(__file__).with_name("sibling_routes.json").read_text(encoding="utf-8"))
    return {urlsplit(base).path.strip("/"): data for base, data in sites.items()}


def pages(site: Path) -> Iterator[tuple[str, str]]:
    for path in site.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        name = path.relative_to(site).as_posix()
        if path.suffix.lower() in (".html", ".htm"):
            yield name, path.read_text(encoding="utf-8")
        elif path.parent.name == "taxon-details" and path.name.endswith(".json.gz"):
            try:
                with gzip.open(path) as stream:
                    for identifier, entry in ijson.kvitems(stream, ""):
                        if not isinstance(entry["html"], str):
                            raise TypeError(f"{identifier} has no HTML text")
                        yield f"{name}#{identifier}", entry["html"]
            except (OSError, EOFError, ZlibError, ijson.JSONError, KeyError, TypeError) as exc:
                raise ValueError(f"{name}: invalid taxon details: {exc}") from exc


def links(page: str, source: str, text: str) -> Iterator[str]:
    for match in _LINK.finditer(text):
        raw = match[2] or match[3] or match[4]
        if not raw:
            continue
        href = html.unescape(raw.strip())
        if href.startswith("../"):
            href = urljoin(f"/{source}/{page}", href)
        if not href.startswith("/") and _HOST not in href.lower():
            continue
        url = urlsplit(href)
        if url.scheme not in ("", "http", "https") or url.netloc.lower() not in ("", _HOST):
            continue
        slug = url.path.removeprefix("/").partition("/")[0]
        if slug != source and slug.lower().endswith("mech"):
            yield url._replace(scheme="", netloc="").geturl()


@lru_cache(maxsize=None)
def record_pattern(template: str) -> re.Pattern[str]:
    pattern = re.escape(template.removesuffix("#detail"))
    for key in ("{id}", "{category}"):
        pattern = pattern.replace(re.escape(key), r"[^/?#]+")
    return re.compile(pattern.replace(re.escape("{number}"), "[1-9][0-9]*"))


def classify(address: str, sites: dict[str, dict]) -> tuple[str, str]:
    """Return the finding and a template independent of the record ID or search term."""
    url = urlsplit(address)
    slug, _, relative = url.path[1:].partition("/")
    path = relative + "index.html" if relative.endswith("/") or not relative else relative
    base = f"/{slug}/"
    query = parse_qs(url.query, keep_blank_values=True)
    fragment = parse_qs(url.fragment, keep_blank_values=True) if "=" in url.fragment else {}
    suffix = "".join(
        sep + "&".join(f"{key}=" for key in sorted(values))
        for sep, values in (("?", query), ("#", fragment))
        if values
    )
    # Collapse the old per-ID links, but retain the names of distinct missing pages.
    pattern = re.sub(r"NCBITaxon_[0-9]+\.html$", "NCBITaxon_{id}.html", relative)
    example = base + pattern + suffix
    if slug not in sites:
        return "unknown Mech", example

    site = sites[slug]
    listing = (site["search"] or "").partition("?")[0]
    known = path == "index.html" or path == listing or path in site.get("pages", [])
    for key, separator, values in (("search", "?", query), ("fragment_search", "#", fragment)):
        if not values:
            continue
        target = site.get(key) or ""
        route, _, params = target.partition(separator)
        word = params.partition("=")[0]
        if word in values:
            term = values[word][0].strip()
            prefix = next((s for s in site.get("unindexed", ()) if term.startswith(s)), None)
            if prefix:
                example += prefix + "{id}"
            if route == path and term and not prefix and "record" not in fragment:
                return "", base + target
        elif not {"q", "search", "query"}.intersection(values):
            continue
        return "ignored search" if known else "unknown route", example

    for template in site.get("records", []):
        candidate = unquote(path)
        if "?" in template or "#" in template:
            sep = "?" if "?" in template else "#"
            field = template.split(sep)[1].split("=")[0]
            value = (query if sep == "?" else fragment).get(field, [""])[0]
            if not value:
                continue
            candidate += sep + field + "=" + value
        elif suffix:
            continue
        if record_pattern(template).fullmatch(candidate):
            return "", base + template

    if known and not suffix:
        return "", base + path
    return "unknown route", example


def probe(address: str) -> str:
    """Only the public Pages host, one GET, no authentication or redirect following."""
    connection = HTTPSConnection(_HOST, timeout=8)
    try:
        target = quote(address.split("#", 1)[0], safe="/%?&=:+,;@!$'()*~")
        connection.request("GET", target)
        return f"HTTP {connection.getresponse().status}"
    except (OSError, HTTPException) as exc:
        return f"probe failed: {exc}"
    finally:
        connection.close()


@dataclass
class Sample:
    page: str
    url: str
    count: int = 0


def report(site: Path, source: str, live: bool) -> int:
    sites = routes()
    groups: dict[tuple[str, str], Sample] = {}
    scanned = total = 0
    try:
        for page, text in pages(site):
            scanned += 1
            for address in links(page, source, text):
                total += 1
                key = classify(address, sites)
                if key not in groups:
                    groups[key] = Sample(page, address)
                groups[key].count += 1
    except (OSError, ValueError) as exc:
        print(f"Could not scan {site}: {exc}", file=sys.stderr)
        return 2
    if not scanned:
        print(f"No built pages in {site}", file=sys.stderr)
        return 2

    print("count\tfinding\tpattern\texample page\texample link\tlive")
    suspects = 0
    for (reason, pattern), sample in sorted(groups.items()):
        status = probe(sample.url) if live else ""
        if reason or (live and not status.startswith("HTTP 2")):
            suspects += 1
            reason = reason or "check response"
        if reason or live:
            print(
                sample.count, reason or "known", pattern, sample.page, sample.url, status, sep="\t"
            )
    print(f"{scanned} pages, {total} sibling links, {suspects} suspect patterns")
    return 0
