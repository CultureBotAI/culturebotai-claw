"""Exercise layered document-map controls for CLAW #1469, 2026-12-12.

The Pathway text check serves this neutral fixture beside its verified viewer assets.
Its JSON receipt records a real desktop or mobile Chrome run at the same project path.
"""

import hashlib
import json
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

LONG_CAPTION = (
    "Current catalogue classification of specialized historical reference and description documents"
)


def stage_documents(site):
    preview = site / "documents"
    preview.mkdir()
    revision = hashlib.sha256(b"two-document-fixture-v1").hexdigest()
    coverage = {"shown": 2, "embedded": 2, "eligible": 2, "total": 2}
    documents = [
        {"id": "a", "label": "Intro", "x": 0.25, "tags": ["blue", "red"], "theme": "Light"},
        {"id": "b", "label": "Notes", "x": 0.75, "tags": ["blue"], "theme": "Dark"},
    ]
    points = [
        {
            "id": row["id"],
            "label": row["label"],
            "page": f"{row['id']}.html",
            "x": row["x"],
            "y": 0.5,
            "metadata": {"tags": row["tags"], "theme": row["theme"]},
        }
        for row in documents
    ]
    group = {
        "id": "g",
        "label": "Collection",
        "page": "g.html",
        "x": 0.5,
        "y": 0.5,
        "members": ["a", "b"],
        "metadata": {"theme": "Light"},
    }
    for row in [*points, group]:
        (preview / row["page"]).write_text(f"<title>{row['label']}</title><p>{row['id']}</p>")
    asset = {
        "format_version": 1,
        "set_id": "documents",
        "entity_type": "document",
        "modality": "text",
        "view_id": "entries",
        "view_label": "Entries",
        "points": points,
        "coverage": coverage,
        "source": {"revision": "fixture-v1", "sha256": revision},
        "frame": {"xmin": 0, "xmax": 1, "ymin": 0, "ymax": 1, "y_direction": "up"},
        "layers": [
            {
                "id": "collections",
                "label": "Collections",
                "entity_type": "collection",
                "parent_sha256": revision,
                "aggregation": "mean-projected-coordinates",
                "coordinate_decimals": 2,
                "coverage": {"shown": 1, "total": 1},
                "points": [group],
            }
        ],
    }
    data = json.dumps(asset).encode()
    (preview / "coordinates.json").write_bytes(data)
    tags = {
        "key": "tag",
        "field": "tags",
        "label": "Tag",
        "kind": "terms",
        "values": ["red", "blue", "unused"],
        "value_labels": {"red": "Red tag", "unused": LONG_CAPTION},
    }
    colors = [
        {"key": "format", "label": "Format", "fields": ["format"], "missing": "Uncatalogued"},
        {"key": "theme", "label": "Theme", "fields": ["theme"], "missing": "Uncatalogued"},
    ]
    entry = {
        "id": "documents",
        "label": "Documents",
        "status": "ready",
        "modality": "text",
        "entity_type": "document",
        "point_format": "saved-coordinates-v1",
        "path": "coordinates.json",
        "sha256": hashlib.sha256(data).hexdigest(),
        "default_view": "collections",
        "preserve_set_param": True,
        "history_mode": "replace",
        "reset_to_default_view": True,
        "view_profiles": {
            "entries": {
                "filters": [tags],
                "search_fields": ["label", "id", "metadata.tags"],
                "colors": colors,
            },
            "collections": {"search_fields": [], "colors": [colors[0]]},
        },
    }
    (preview / "index.json").write_text(
        json.dumps({"format_version": 1, "sets": [entry], "default_set": entry["id"]})
    )
    (preview / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Documents</title>'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<link rel="stylesheet" href="../preview/viewer.css"><main><h1>Documents</h1>'
        '<section aria-label="Document map" data-claw-map data-index="index.json" data-record-root="./">'
        '</section></main><script type="module" src="../preview/viewer.js"></script>'
    )


def check_documents(browser, origin, width):
    page = browser.new_page(
        viewport={"width": width, "height": 850},
        forced_colors="active" if width < 500 else "none",
        is_mobile=width < 500,
        device_scale_factor=3 if width < 500 else 1,
    )
    try:
        page.goto(
            f"{origin}/documents/?mode=entries&tag=red&q=intro+a+blue&color=theme&set=host&campaign=trial#map"
        )
        status = page.locator("[data-map-status]")
        expect(status).to_have_text("1 matching records.")
        result = page.locator("[data-map-results] li")
        expect(result).to_have_attribute("data-map-point", "a")
        expect(result).to_contain_text("Theme: Light")
        tag = page.get_by_role("combobox", name="Tag")
        expect(tag.locator("option")).to_have_text(
            ["All (2)", "Red tag (1)", "blue (2)", f"{LONG_CAPTION} (0)"]
        )
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        ), "Long menu option overflows the viewport"
        legend = page.locator("[data-map-legend] li")
        expect(legend).to_have_text(["Light (1)", "Dark (1)"])
        initial_history = page.evaluate("history.length")
        view = page.get_by_role("combobox", name="Projection view")
        view.select_option("collections")
        expect(status).to_have_text(
            "0 matching records. Unavailable in this view: Search, Tag. Clear the selection to see records."
        )
        expect(result).to_have_count(0)
        expect(page.get_by_role("searchbox")).to_be_disabled()
        tag = page.locator("[data-map-filter=tag]")
        expect(tag).to_have_value("red")
        expect(page.locator("[data-map-legend]")).to_contain_text("color choice is unavailable")
        clear = page.get_by_role("button", name="Clear unavailable search")
        clear.press("Enter")
        expect(view).to_be_focused()
        expect(status).to_have_text(
            "0 matching records. Unavailable in this view: Tag. Clear the selection to see records."
        )
        assert "q" not in parse_qs(urlsplit(page.url).query)
        expect(tag).to_have_value("red")
        reset = page.get_by_role("button", name="Reset map")
        tag.focus()
        tag.press("Home")
        expect(tag).to_be_hidden()
        expect(page.locator('[aria-label="Map filters"]')).to_be_hidden()
        expect(reset).to_be_focused()
        expect(result).to_have_attribute("data-map-point", "g")
        reset.press("Enter")
        expect(status).to_have_text("1 matching records.")
        expect(result).to_have_attribute("data-map-point", "g")
        expect(reset).to_be_focused()
        expect(page.locator("[data-map-color]")).to_have_value("format")
        assert parse_qs(urlsplit(page.url).query) == {"campaign": ["trial"], "set": ["host"]}
        assert (
            urlsplit(page.url).fragment == "map"
            and page.evaluate("history.length") == initial_history
        )
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        page.goto(f"{origin}/documents/?q=%20")
        expect(status).to_have_text("1 matching records.")
        expect(clear).to_be_hidden()
        return {
            "width": width,
            "filtered_id": "a",
            "unavailable_count": 0,
            "reset_id": "g",
            "layout_width": page.evaluate("document.documentElement.clientWidth"),
        }
    finally:
        page.close()
