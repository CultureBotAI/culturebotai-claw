"""What a generated site must hold to, checked once for the fleet.

Phase 6 item 1 (#132), the half that is not page budgets (#229). The criterion
is that common site behaviour is "tested once centrally".

No Mech has an accessibility or asset check today, and there is no site shell to
consolidate -- so unlike the source catalogue or the graph auditor, there is no
existing implementation to generalize from. What made building this defensible
anyway is that CommunityMech and TraitMech both publish rendered pages that
are tracked in the repository, so every rule below was measured before it was
written.

Measured on CommunityMech's 330 published pages and TraitMech's 490:

    missing <title>                 0 and 0
    missing <html lang>             0 and 0
    images without alt              0 and 0
    broken internal references      0 and 0
    heading levels skipped          3 and 0
    external asset loads            0 and 353

"The pages to check" and "the root references resolve against" are separate
settings, because TraitMech shows they are not the same thing: it checks pages/
and serves its whole repository, so ten of its trait pages legitimately link
../../../app/discussions/. A reference that leaves the published root is neither
resolved nor broken but REFERENCE_OUTSIDE_SITE -- answering it from the checkout
would answer a different question, whether a file exists here rather than
whether the site serves it, and on a Mech whose site is a build directory that
answers yes to something that 404s (#238).

TraitMech's 353 are one `<script>` per trait page pulling a charting library
from cdn.jsdelivr.net. That is a real dependency on a third party to render a
published page, and `allowed_hosts` is how a repository says it is deliberate
rather than how the check is silenced.

How a reference is resolved is three decisions, each of which was wrong once
(#239, #240, #241). It is percent-decoded first, because `%20` is the correct way
to write a space and comparing the encoded form against a filename called a
working link broken. It is resolved against `<base href>` when the page sets one,
because that is what the reader's browser does. And each path component is
matched against its parent's listing rather than handed to `Path.is_file()`,
because a case-insensitive filesystem answers for `REAL.html` when the file is
`real.html` -- so the check passed on a laptop while the live Linux page 404s.
`srcset` is read as the candidate list it is, since a responsive image is
otherwise invisible to every rule below.

Two things this deliberately does not try to do.

Parse with regexes. The first measurement did, and reported 328 of 330
CommunityMech pages as loading external assets. They were `<a href>` links in
page content -- normal, and nothing to do with what a page depends on to render.
A rule built on that measurement would have been wrong about every page.

Check template sources. Point this at Jekyll input rather than built output and
it reports `schema.html` missing because the repository holds `schema.md`, and
`{{ '/' | relative_url }}` as a dangling reference. Neither is a defect; both
are the checker being run one step too early. Run it on built output. An
unrendered expression that survives into built output is reported as
UNRENDERED_TEMPLATE rather than as a broken link, because there the build, not
the reference, is what went wrong.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Iterable, Sequence
from urllib.parse import unquote, urlparse

if TYPE_CHECKING:
    from kg_microbe_fleet import MechDefinition

__all__ = [
    "ASSET_TAGS",
    "LINK_ASSET_RELS",
    "Finding",
    "PageFacts",
    "check_page",
    "check_site",
    "read_page",
    "site_asset_base",
    "site_base_path",
]

# Tags whose reference is fetched to render the page. `<a href>` is deliberately
# absent: linking out is what a link is for.
ASSET_TAGS = {
    "script": "src",
    "img": "src",
    "iframe": "src",
    "source": "src",
    "video": "src",
    "audio": "src",
    "embed": "src",
    "link": "href",
}

# `<link>` is the one asset tag that is usually not an asset. A stylesheet or an
# icon is fetched to render the page; rel="canonical" or rel="alternate" is a
# statement about the page that no browser fetches. Treating those as asset
# loads would report every page carrying a canonical URL as depending on a third
# party, which is the opposite of true.
LINK_ASSET_RELS = frozenset(
    {"stylesheet", "icon", "shortcut", "apple-touch-icon", "preload", "manifest"}
)

# `srcset` is a comma-separated candidate list with optional descriptors --
# "a.png 1x, a@2x.png 2x" -- so it cannot be another ASSET_TAGS entry. Without
# it a responsive image is invisible to every rule: <picture><source srcset>
# is the standard pattern, and neither declared corpus happened to use it (#239).
SRCSET_TAGS = frozenset({"img", "source"})

_NOT_A_FILE = ("mailto:", "data:", "javascript:", "tel:")

# Jinja, Liquid and ERB left in a reference. Reporting these as broken links
# would be a lie -- the reference is not wrong, it was never rendered -- and
# on a built site an unrendered expression is itself the defect worth naming.
_TEMPLATE_MARKERS = ("{{", "}}", "{%", "<%")


@dataclass(frozen=True)
class Finding:
    code: str
    page: str
    detail: str

    def __str__(self) -> str:
        return f"{self.page}: {self.code}: {self.detail}"


@dataclass
class PageFacts:
    """What one page says about itself."""

    title: str = ""
    lang: str = ""
    headings: list[int] = field(default_factory=list)
    assets: list[tuple[str, str]] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    images_without_alt: int = 0
    base: str = ""


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.facts = PageFacts()
        self._in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = {name.lower(): (value or "") for name, value in attrs}
        if tag == "html":
            self.facts.lang = attributes.get("lang", "")
        elif tag == "title":
            self._in_title = True
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.facts.headings.append(int(tag[1]))
        elif tag == "a":
            target = attributes.get("href", "")
            if target:
                self.facts.links.append(target)

        if tag == "base" and not self.facts.base:
            # Only the first <base href> counts; later ones are ignored by
            # browsers, so honouring them would judge references against a
            # directory the reader's browser never uses.
            self.facts.base = attributes.get("href", "")

        if tag in SRCSET_TAGS:
            for candidate in _srcset_candidates(attributes.get("srcset", "")):
                self.facts.assets.append((tag, candidate))

        if tag in ASSET_TAGS and self._is_asset(tag, attributes):
            reference = attributes.get(ASSET_TAGS[tag], "")
            if reference:
                self.facts.assets.append((tag, reference))
        elif tag == "link":
            # Not an asset, but still a reference that can dangle.
            reference = attributes.get("href", "")
            if reference:
                self.facts.links.append(reference)

        if tag == "img" and "alt" not in attributes:
            # An empty alt is a decision -- "this image carries no meaning".
            # A missing one is silence, and a screen reader reads the filename.
            self.facts.images_without_alt += 1

    @staticmethod
    def _is_asset(tag: str, attributes: dict[str, str]) -> bool:
        if tag != "link":
            return True
        rels = attributes.get("rel", "").lower().split()
        return any(rel in LINK_ASSET_RELS for rel in rels)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.facts.title += data


def _srcset_candidates(value: str) -> list[str]:
    """The URLs in a srcset, without their density or width descriptors."""
    candidates = []
    for part in value.split(","):
        url = part.strip().split()[0] if part.strip() else ""
        if url:
            candidates.append(url)
    return candidates


def read_page(html: str) -> PageFacts:
    reader = _Reader()
    reader.feed(html)
    reader.close()
    return reader.facts


def _is_external(reference: str) -> bool:
    if reference.startswith("//"):
        return True
    return urlparse(reference).scheme in ("http", "https")


def _host(reference: str) -> str:
    if reference.startswith("//"):
        reference = "https:" + reference
    return urlparse(reference).netloc.lower()


def _check_facts(
    facts: PageFacts, page: str, allowed_hosts: Sequence[str]
) -> list[Finding]:
    findings: list[Finding] = []

    if not facts.title.strip():
        findings.append(
            Finding(
                "MISSING_TITLE",
                page,
                "no non-empty <title>; a browser tab, a bookmark and a search "
                "result all show it",
            )
        )
    if not facts.lang.strip():
        findings.append(
            Finding(
                "MISSING_LANG",
                page,
                "<html> has no lang attribute, so a screen reader must guess "
                "the pronunciation",
            )
        )
    if facts.images_without_alt:
        findings.append(
            Finding(
                "IMAGE_WITHOUT_ALT",
                page,
                f"{facts.images_without_alt} <img> without an alt attribute; "
                'alt="" is the way to say an image is decorative',
            )
        )

    allowed = {host.lower() for host in allowed_hosts}
    for tag, reference in facts.assets:
        if not _is_external(reference):
            continue
        host = _host(reference)
        if host not in allowed:
            findings.append(
                Finding(
                    "EXTERNAL_ASSET",
                    page,
                    f"<{tag}> loads from {host}; the page then depends on a "
                    f"third party to render",
                )
            )

    levels = facts.headings
    if levels:
        if levels[0] != 1:
            findings.append(
                Finding(
                    "HEADING_DOES_NOT_START_AT_H1",
                    page,
                    f"first heading is h{levels[0]}",
                )
            )
        for before, after in zip(levels, levels[1:]):
            if after - before > 1:
                findings.append(
                    Finding(
                        "HEADING_LEVEL_SKIPPED",
                        page,
                        f"h{before} is followed by h{after}, so anything "
                        f"navigating by heading loses a level",
                    )
                )
                break

    return findings


def check_page(
    html: str, page: str, *, allowed_hosts: Sequence[str] = ()
) -> list[Finding]:
    """Judge one page against the contract."""
    return _check_facts(read_page(html), page, allowed_hosts)


def _exists_case_exactly(
    root: Path, relative: PurePosixPath, listings: dict[Path, set[str] | None]
) -> Path | None:
    """Resolve `relative` under `root`, matching each name exactly.

    `Path.is_file()` asks the filesystem, and on macOS the filesystem says yes to
    `REAL.html` when the file is `real.html`. The site is served from Linux, so
    that answer is wrong there and the check passes on a laptop while the live
    page 404s. #240, the same machine-dependence #203 moved off the filesystem
    for a different check. Walking each component against its parent's listing
    gives the same verdict everywhere.
    """
    current = root
    # PurePosixPath has already dropped "." and empty components.
    for part in relative.parts:
        if current not in listings:
            try:
                listings[current] = {entry.name for entry in current.iterdir()}
            except (NotADirectoryError, PermissionError, FileNotFoundError):
                listings[current] = None
        names = listings[current]
        if names is None or part not in names:
            return None
        current = current / part
    return current


def site_base_path(mech: MechDefinition) -> str:
    """The URL prefix where this repository publishes the checked tree."""
    settings = mech.capabilities["site_contract"].settings
    return settings.get("base_path", f"/{mech.github.rsplit('/', 1)[-1]}/")


def site_asset_base(mech: MechDefinition) -> str:
    """Public URL of the directory used for local asset resolution."""
    owner = mech.github.split("/", 1)[0].lower()
    project = site_base_path(mech).rstrip("/")
    settings = mech.capabilities["site_contract"].settings
    # Pages serves docs/ at the project root. A pages/ subtree keeps its name.
    root = settings.get("published_root", settings["site_path"])
    mount = "/pages" if root == "pages" else ""
    return f"https://{owner}.github.io{project}{mount}/"


def _published_path(reference: str, prefix: str) -> str:
    """Remove one exact project prefix from a site-absolute URL path."""
    path = unquote(reference)
    if prefix and reference.startswith("/"):
        if path == prefix:
            return "/"
        if path.startswith(prefix + "/"):
            return path[len(prefix):]
    return path


def _resolution_base(
    root: Path, page: Path, facts: PageFacts, reference: str, prefix: str
) -> Path | None:
    """The directory a reference is relative to, or None if it is not local.

    `<base href>` redefines that for every relative reference on the page, so
    ignoring it judges them all against the wrong directory (#241).

    Two details a first pass got wrong, both of which browsers get right:

    A base is a URL, not a directory. `<base href="sub">` makes the document's
    base `/sub`, and `real.html` beside it resolves to `/real.html` -- the last
    segment is replaced, not descended into. Only a trailing slash means
    "inside".

    An external base moves every relative reference on the page to another
    origin, so none of them is a reference to this site. Resolving them here
    reported a page's own links as broken; returning None says there is nothing
    local to check.
    """
    if reference.startswith("/"):
        return root
    base = facts.base.strip()
    if not base:
        return page.parent
    if _is_external(base):
        return None
    start = root if base.startswith("/") else page.parent
    trimmed = _published_path(base, prefix).lstrip("/") if base.startswith("/") else base
    if not trimmed.endswith("/"):
        # Replace the last segment, the way a relative URL does.
        trimmed = trimmed.rpartition("/")[0]
    return start / trimmed


class _Outside:
    """A reference that leaves the published site. Neither resolved nor broken:
    what is served beyond the declared root is not this check's to know."""

    def __bool__(self) -> bool:
        return False


_OUTSIDE = _Outside()


def _resolves(
    root: Path,
    page: Path,
    facts: PageFacts,
    reference: str,
    listings: dict[Path, set[str] | None],
    prefix: str,
) -> bool | _Outside:
    # A leading "/" is site-absolute, not filesystem-absolute. Resolving it
    # against the filesystem would look outside the site and, on a machine that
    # happens to have /assets, wrongly pass.
    base = _resolution_base(root, page, facts, reference, prefix)
    if base is None:
        # The page is based at another origin; this is not a local reference.
        return True
    combined = (base / _published_path(reference, prefix).lstrip("/")).resolve()
    try:
        relative = PurePosixPath(combined.relative_to(root.resolve()).as_posix())
    except ValueError:
        # Outside the published root. Asking the checkout would answer a
        # different question -- whether a file exists here, not whether the site
        # serves it -- and on a Mech whose site is a build directory it would
        # answer yes to something that 404s (#238).
        return _OUTSIDE

    found = _exists_case_exactly(root.resolve(), relative, listings)
    if found is None:
        return False
    if found.is_file():
        return True
    # A directory reference is served as its index.
    return _exists_case_exactly(found, PurePosixPath("index.html"), listings) is not None


def check_site(
    root: Path,
    *,
    allowed_hosts: Sequence[str] = (),
    pages: Iterable[Path] | None = None,
    published_root: Path | None = None,
    base_path: str = "/",
    asset_base: str | None = None,
) -> list[Finding]:
    """Judge every page, and resolve every internal reference.

    Reference resolution needs the whole site, which is why it lives here rather
    than in `check_page`: a page cannot know whether its neighbour exists.

    `root` is the set of pages to check. `published_root` is what a site-absolute
    reference means and how far a relative one may climb; it defaults to `root`.
    They are not always the same directory: TraitMech checks `pages/` but serves
    its whole repository, and ten of its trait pages legitimately link
    `../../../app/discussions/`. Conflating the two made those references
    unresolvable inside the site and silently resolved against the checkout
    instead (#238).

    The URL prefix named by `base_path` is optional on site-absolute paths.
    Relative links still resolve from the page or its HTML base.
    Absolute assets under the project's own ``asset_base`` must exist locally.
    Other projects on the same host remain external.

    Check a finished build whose files remain stable during this call. Directory
    listings are reused across its links and pages, then discarded; a subsequent
    call reads fresh listings from disk. Exact-case resolution must not enumerate
    a large site's directories again for every record link.
    """
    root = Path(root)
    published = Path(published_root) if published_root is not None else root
    prefix = ("/" + base_path.strip("/")).rstrip("/")
    found = sorted(pages) if pages is not None else sorted(root.rglob("*.html"))
    findings: list[Finding] = []
    listings: dict[Path, set[str] | None] = {}

    for path in found:
        name = path.relative_to(root).as_posix()
        html = path.read_text(encoding="utf-8", errors="replace")
        facts = read_page(html)
        if asset_base:
            # Recovery pages use full URLs because they can be served at any depth.
            facts.assets = [
                (tag, prefix + "/" + ref[len(asset_base):] if ref.startswith(asset_base) else ref)
                for tag, ref in facts.assets
            ]
        findings.extend(_check_facts(facts, name, allowed_hosts))

        references = [reference for _, reference in facts.assets] + facts.links
        for reference in references:
            target = reference.split("#", 1)[0].split("?", 1)[0].strip()
            if not target or _is_external(target) or target.startswith(_NOT_A_FILE):
                continue
            if any(marker in target for marker in _TEMPLATE_MARKERS):
                findings.append(
                    Finding(
                        "UNRENDERED_TEMPLATE",
                        name,
                        f"{target!r} still carries a template expression, so "
                        f"this is a template rather than a built page",
                    )
                )
                continue
            verdict = _resolves(published, path, facts, target, listings, prefix)
            if verdict is _OUTSIDE:
                findings.append(
                    Finding(
                        "REFERENCE_OUTSIDE_SITE",
                        name,
                        f"{target!r} climbs out of the published site; nothing "
                        f"here can say whether it is served",
                    )
                )
            elif not verdict:
                findings.append(
                    Finding(
                        "BROKEN_REFERENCE", name, f"{target!r} resolves to nothing"
                    )
                )

    return findings
