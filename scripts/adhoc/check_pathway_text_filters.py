"""Stage and compare PathwayMech text-map cohorts for CLAW #1469, 2026-12-12.

Inputs are the immutable PathwayMech #914 text bundle and its original native pages.
Outputs are an isolated local preview and a JSON receipt of the real browser checks.
"""

import argparse
import hashlib
import json
import re
import shutil
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode, urlsplit

from check_saved_view_profiles import check_documents, stage_documents
from playwright.sync_api import expect, sync_playwright

REVISION = "50559c477d1b0e26b5b4de515d8b6ab29dda5e77"
NATIVE = "fc0dd7d239b13078f39d1c2580c079ef8008e8b8b20b9fc8605f054ea1778475"
TEXT = "647eb40945d3429f48628d157e4c98cd0dae23ece1f25b29a0b9f7cd00502d17"
YEAST = "Saccharomyces cerevisiae"
FILTERS = [
    {
        "key": "type",
        "field": "pathway_type",
        "label": "Pathway type",
        "kind": "text",
        "values": ["carbohydrate-metabolism", "central-carbon-and-energy"],
    },
    {
        "key": "taxon",
        "field": "taxa",
        "label": "Organism",
        "kind": "terms",
        "values": [YEAST, "Saccharomyces cerevisiae S288C"],
    },
    {"key": "grounding", "field": "has_proteins", "label": "Protein grounding", "kind": "boolean"},
]
VIEWER = Path(__file__).resolve().parents[2] / "src/kg_microbe_embeddings/viewer"


def verified(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Source digest differs for {path.name}")
    return data


def stage(bundle, pages, root, canary):
    native = verified(pages / "map.html", NATIVE)
    data = verified(bundle / "pathway-text.json", TEXT)
    asset = json.loads(data)
    assert asset["source"]["revision"] == REVISION
    rows = asset["points"]
    coverage = asset["coverage"]
    if canary:
        rows = [row for row in rows if YEAST in row["metadata"]["taxa"]]
        assert len(rows) == 11
        coverage = {**coverage, "shown": len(rows)}
        data = json.dumps(
            {**asset, "coverage": coverage, "points": rows}, ensure_ascii=False
        ).encode()
    else:
        assert len(rows) == coverage["shown"] == 270 and coverage["total"] == 330
    site = root / "PathwayMech/pages"
    preview = site / "preview"
    preview.mkdir(parents=True)
    (site / "records").mkdir()
    (site / "map.html").write_bytes(native)
    (site / "assets").mkdir()
    for path in ("style.css", "assets/pathway-network.js", "assets/pathway-network.css"):
        shutil.copyfile(pages / path, site / path)
    for row in rows:
        path = Path(row["page"])
        assert path.parent == Path("records") and path.suffix == ".html"
        shutil.copyfile(pages / path, site / path)
    manifest = json.loads((VIEWER / "release.json").read_text())
    for name in ("viewer.js", "viewer.css"):
        (preview / name).write_bytes(verified(VIEWER / name, manifest["files"][name]))
    (preview / "points.json").write_bytes(data)
    index = json.loads((bundle / "index.json").read_text())
    (entry,) = [item for item in index["sets"] if item["id"] == "pathway-text"]
    assert entry["sha256"] == TEXT
    entry.update(
        path="points.json",
        sha256=hashlib.sha256(data).hexdigest(),
        coverage=coverage,
        view_profiles={
            asset["view_id"]: {
                "filters": FILTERS,
                "search_fields": ["label", "id", "metadata.taxa"],
            }
        },
    )
    (preview / "index.json").write_text(
        json.dumps({"format_version": 1, "sets": [entry], "default_set": entry["id"]})
    )
    population = (
        "This canary shows the 11 baker’s yeast records from the 270-point projection."
        if canary
        else "This preview shows the full 270-point text projection."
    )
    (preview / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Pathway text map preview</title>'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<link rel="stylesheet" href="viewer.css"><main><h1>Pathway text map preview</h1>'
        f"<p>{population} The catalogue contains 330 pathways. The pilot offers two pathway "
        "types, two yeast taxon terms and recorded protein grounding. Option counts use the "
        "whole displayed projection.</p>"
        '<section aria-label="Pathway text map" data-claw-map data-index="index.json" '
        'data-record-root="../"></section></main><script type="module" src="viewer.js"></script>'
    )


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def compare(browser, origin, width, canary):
    context = browser.new_context(
        viewport={"width": width, "height": 850}, forced_colors="active" if width < 500 else "none"
    )
    try:
        native, shared = context.new_page(), context.new_page()
        # Observe the native script's own post-render flags; no copy of its matching logic.
        native.add_init_script("""const parse = JSON.parse;
          JSON.parse = function(...args) {
            const value = parse.apply(this, args);
            if (Array.isArray(value?.points) && value.count === 270) window.originalPoints = value.points;
            return value;
          };""")
        cases = [{"taxon": YEAST, "type": "carbohydrate-metabolism", "grounding": "yes"}]
        if not canary:
            cases += [
                {},
                {"taxon": YEAST},
                {"type": "carbohydrate-metabolism"},
                {"grounding": "no"},
                {"taxon": YEAST, "grounding": "no"},
                {"taxon": "Saccharomyces cerevisiae S288C"},
                {"q": "Glycogen catabolism WikiPathways:WP478"},
                {
                    "q": "glycogen",
                    "type": "carbohydrate-metabolism",
                    "taxon": YEAST,
                    "grounding": "yes",
                },
            ]
        shown = 11 if canary else 270
        receipts = []
        for case in cases:
            search = urlencode({**case, "campaign": "preview"})
            native.goto(f"{origin}/map.html?{search}")
            shared.goto(f"{origin}/preview/?{search}#map")
            expect(native.locator("#map-status")).to_contain_text("of 270 markers visible")
            for key, value in case.items():
                selector = {
                    "type": "type",
                    "taxon": "taxon",
                    "grounding": "grounding",
                    "q": "query",
                }[key]
                expect(native.locator(f"#map-{selector}")).to_have_value(value)
            expected = native.evaluate("""() => window.originalPoints.filter(p => p._active)
                                                .map(p => [p.id, p.slug])""")
            expect(shared.locator("[data-map-status]")).to_have_text(
                re.compile(rf"^{len(expected)} matching records\.")
            )
            links = []
            for start in range(0, max(1, len(expected)), 20):
                if start:
                    shared.get_by_role("button", name="Next").click()
                links.extend(
                    shared.locator("[data-map-results] li").evaluate_all("""rows => rows.map(
                    li => [li.dataset.mapPoint, new URL(li.querySelector('a').href).pathname])""")
                )
            assert links == [
                [rid, f"/PathwayMech/pages/records/{slug}.html"] for rid, slug in expected
            ]
            expect(shared.locator("[data-map-coverage]")).to_contain_text(f"{shown} of 330 shown")
            receipt_hash = hashlib.sha256(json.dumps(links).encode()).hexdigest()
            receipts.append(
                {"constraints": case, "count": len(links), "ordered_id_url_sha256": receipt_hash}
            )
        if not canary:
            # A retired bookmark stays empty and a keyboard reset preserves host-owned state.
            shared.goto(f"{origin}/preview/?type=retired&campaign=preview#map")
            expect(shared.locator("[data-map-status]")).to_have_text("0 matching records.")
            control = shared.get_by_role("combobox", name="Pathway type")
            retired = control.locator('option[value="retired"]')
            expect(retired).to_have_count(1)
            control.focus()
            control.press("a")
            expect(retired).to_have_count(0)
            expect(shared.locator("[data-map-status]")).to_contain_text(
                f"{shown} matching records."
            )
            shared.go_back()
            expect(shared.locator("[data-map-status]")).to_have_text("0 matching records.")
            expect(control).to_be_focused()
            expect(retired).to_have_count(1)
            shared.get_by_role("button", name="Reset search and filters").press("Enter")
            expect(retired).to_have_count(0)
            expect(shared.locator("[data-map-status]")).to_contain_text(
                f"{shown} matching records."
            )
            assert (
                urlsplit(shared.url).query == "campaign=preview"
                and urlsplit(shared.url).fragment == "map"
            )
            shared.go_back()
            expect(shared.locator("[data-map-status]")).to_have_text("0 matching records.")
            shared.go_forward()
            expect(shared.locator("[data-map-status]")).to_contain_text(
                f"{shown} matching records."
            )
            assert shared.evaluate("document.documentElement.scrollWidth <= innerWidth")
            first = shared.locator("[data-map-results] li").first
            rid = first.get_attribute("data-map-point")
            link = first.get_by_role("link")
            destination = link.evaluate("a => a.href")
            with shared.expect_response(
                lambda r: r.url == destination and r.request.is_navigation_request()
            ) as navigation:
                link.press("Enter")
            expect(shared).to_have_url(destination)
            assert navigation.value.ok
            expect(shared.locator("body")).to_contain_text(rid)
            shared.go_back()
            expect(shared.locator("[data-map-results] a").first).to_be_focused()
        return {"width": width, "forced_colors": width < 500, "comparisons": receipts}
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--pages", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New preview directory")
    parser.add_argument("--canary", action="store_true", help="Run one compound-cohort comparison")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output directory for this run.")
    stage(args.bundle, args.pages, args.output, args.canary)
    if not args.canary:
        stage_documents(args.output / "PathwayMech/pages")
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(QuietHandler, directory=args.output)
    ) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with (
                sync_playwright() as playwright,
                playwright.chromium.launch(channel="chrome") as browser,
            ):
                origin = f"http://127.0.0.1:{server.server_port}/PathwayMech/pages"
                results = [
                    compare(browser, origin, width, args.canary)
                    for width in ([1280] if args.canary else [1280, 390])
                ]
                documents = (
                    []
                    if args.canary
                    else [check_documents(browser, origin, width) for width in (1280, 390, 320)]
                )
        finally:
            server.shutdown()
            worker.join()
    report = json.dumps(
        {
            "source": REVISION,
            "native_html_sha256": NATIVE,
            "source_text_sha256": TEXT,
            "results": results,
            "document_view_profiles": documents,
        },
        indent=2,
    )
    (args.output / "receipt.json").write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    main()
