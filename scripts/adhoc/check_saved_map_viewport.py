"""Check opt-in map navigation in Chromium for CLAW #1470, 2026-12-12.

Inputs are the shared viewer and an optional staged PathwayMech text pages directory.
Outputs are a project-prefixed document fixture and a JSON browser receipt.
"""

import argparse
import hashlib
import json
import math
import shutil
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from check_saved_view_profiles import stage_documents
from playwright.sync_api import expect, sync_playwright

VIEWER = Path(__file__).resolve().parents[2] / "src/kg_microbe_embeddings/viewer"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def opt_in(source, marker="data-claw-map"):
    assert source.count(marker) == 1
    return source.replace(marker, marker + ' data-map-viewport="pan-zoom"')


def stage(root, text_pages):
    pages = root / "Mech/pages"
    assets = pages / "preview"
    assets.mkdir(parents=True)
    for file, checksum in json.loads((VIEWER / "release.json").read_bytes())["files"].items():
        source = VIEWER / file
        assert hashlib.sha256(source.read_bytes()).hexdigest() == checksum
        shutil.copyfile(source, assets / file)
    stage_documents(pages)
    directory = pages / "documents"
    host = directory / "index.html"
    (directory / "original.html").write_bytes(host.read_bytes())
    host.write_text(opt_in(host.read_text()))
    asset = directory / "coordinates.json"
    data = json.loads(asset.read_bytes())
    a, b = data["points"]
    data["points"].extend(
        [
            {**b, "id": "b2", "label": "Appendix", "page": "b2.html"},
            {
                **a,
                "id": "many",
                "label": "Editions",
                "x": 0.5,
                "y": 0.2,
                "links": [
                    {"label": "First", "page": a["page"]},
                    {"label": "Second", "page": b["page"]},
                ],
            },
        ]
    )
    data["coverage"] = dict.fromkeys(data["coverage"], len(data["points"]))
    (directory / "b2.html").write_text("<title>Appendix</title><p>b2</p>")
    asset.write_text(json.dumps(data))
    index = directory / "index.json"
    entries = json.loads(index.read_bytes())
    entries["sets"][0]["sha256"] = hashlib.sha256(asset.read_bytes()).hexdigest()
    index.write_text(json.dumps(entries))
    if text_pages:
        # Use the original text release, host adapter, and route. Only its viewer
        # files and the explicit opt-in attribute differ inside this local copy.
        dest = root / "PathwayMech/pages"
        dest.mkdir(parents=True)
        for file in ["map.html", "style.css"]:
            shutil.copyfile(text_pages / file, dest / file)
        (dest / "map.html").write_text(opt_in((dest / "map.html").read_text(), 'id="map-host"'))
        shared = dest / "map-preview"
        shared.mkdir()
        for file in ["route.js", "pathway-text.json", "pathway-text-index.json"]:
            shutil.copyfile(text_pages / "map-preview" / file, shared / file)
        for file in ["viewer.js", "viewer.css"]:
            shutil.copyfile(assets / file, shared / file)
        shutil.copytree(text_pages / "assets", dest / "assets")


def marks(page):
    return page.evaluate("window.visibleMarks")


def event_position(canvas, point):
    canvas.scroll_into_view_if_needed()
    box = canvas.bounding_box()
    borders = canvas.evaluate("c => [c.clientLeft, c.clientTop]")
    return [box["x"] + borders[0] + point[0], box["y"] + borders[1] + point[1]]


def verify(browser, origin, width, dpr, text, canary):
    phone = width < 500
    with browser.new_context(
        viewport={"width": width, "height": 844},
        device_scale_factor=dpr,
        is_mobile=phone,
        has_touch=phone,
    ) as context:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""window.visibleMarks = [];
          const transform = CanvasRenderingContext2D.prototype.setTransform;
          CanvasRenderingContext2D.prototype.setTransform = function(...args) {
            if (this.canvas.hasAttribute('data-map-canvas')) window.visibleMarks = [];
            return transform.apply(this, args);
          };
          const arc = CanvasRenderingContext2D.prototype.arc;
          CanvasRenderingContext2D.prototype.arc = function(x,y,r,...args) {
            if (this.canvas.hasAttribute('data-map-canvas') && r === 3) window.visibleMarks.push([x,y]);
            return arc.call(this,x,y,r,...args);
          };""")
        route = origin + "/Mech/pages/documents/index.html?mode=entries&source=fixture#map"
        page.goto(route)
        status = page.locator("[data-map-status]")
        expect(status).to_contain_text("4 matching records")
        canvas = page.locator("canvas")
        controls = page.get_by_role("group", name="Map viewport")
        zoom = page.locator("[data-map-zoom]")
        hover = page.locator("[data-map-hover]")
        selected = page.locator("[data-map-selected]")
        source_order = page.locator("[data-map-results] > li").evaluate_all(
            "els => els.map(e=>e.dataset.mapPoint)"
        )
        initial = marks(page)
        assert len(initial) == 4 and initial[1] == initial[2]
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        assert canvas.evaluate("c => c.width === Math.round(c.clientWidth*devicePixelRatio)")
        pointer = event_position(canvas, initial[0])
        page.mouse.move(*pointer)
        expect(hover).to_have_text("Intro (a)")
        for key in ["altKey", "ctrlKey", "metaKey", "shiftKey"]:
            assert canvas.evaluate(
                """(c, key) => c.dispatchEvent(new WheelEvent('wheel',
                   {cancelable: true, deltaY: -40, [key]: true}))""",
                key,
            ), key
        expect(zoom).to_have_text("Zoom 100%")
        page.mouse.wheel(0, -60)
        expect(zoom).to_have_text("Zoom 115%")
        assert math.dist(marks(page)[0], initial[0]) < 1
        page.mouse.down()
        page.mouse.move(pointer[0] + 25, pointer[1] + 13, steps=5)
        page.mouse.up()
        assert page.url == route and selected.locator("a").count() == 0
        moved = marks(page)[0]
        assert math.dist(moved, [initial[0][0] + 25, initial[0][1] + 13]) < 1
        page.mouse.click(*event_position(canvas, moved))
        page.wait_for_url("**/a.html")
        expect(page.locator("p")).to_have_text("a")
        page.go_back()
        expect(selected.locator("a")).to_be_focused()
        expect(zoom).to_have_text("Zoom 115%")
        assert math.dist(marks(page)[0], moved) < 1
        reset = controls.get_by_role("button", name="Reset viewport")
        reset.press("Enter")
        expect(reset).to_be_focused()
        assert marks(page) == initial and page.url == route
        if not canary:
            for index, expected in [(1, ["b", "b2"]), (3, ["many"])]:
                page.mouse.click(*event_position(canvas, initial[index]))
                assert (
                    selected.locator("[data-map-point]").evaluate_all(
                        "els => els.map(e=>e.dataset.mapPoint)"
                    )
                    == expected
                )
                assert page.url == route
            selected.locator("summary").press("Enter")
            assert selected.locator("a").evaluate_all(
                "els=>els.map(e=>new URL(e.href).pathname.split('/').at(-1))"
            ) == ["a.html", "b.html"]
            for label, expected in [("Zoom in", "Zoom 800%"), ("Zoom out", "Zoom 50%")]:
                button = controls.get_by_role("button", name=label)
                for _ in range(11):
                    button.press("Enter")
                expect(zoom).to_have_text(expected)
            reset.press("Enter")
            controls.get_by_role("button", name="Pan right").press("Enter")
            assert marks(page)[0][0] < initial[0][0]
            reset.press("Enter")
            assert source_order == page.locator("[data-map-results] > li").evaluate_all(
                "els => els.map(e=>e.dataset.mapPoint)"
            )
            if phone:
                assert canvas.evaluate("c=>getComputedStyle(c).touchAction") == "auto"
                point = event_position(canvas, initial[0])
                client = context.new_cdp_session(page)
                before_scroll = page.evaluate("scrollY")
                client.send(
                    "Input.synthesizeScrollGesture",
                    {"x": point[0], "y": point[1], "yDistance": -95, "gestureSourceType": "touch"},
                )
                page.wait_for_function("previous => scrollY !== previous", arg=before_scroll)
                expect(zoom).to_have_text("Zoom 100%")
                assert marks(page) == initial
                point = event_position(canvas, initial[0])
                client.send(
                    "Input.synthesizePinchGesture",
                    {
                        "x": point[0],
                        "y": point[1],
                        "scaleFactor": 1.5,
                        "gestureSourceType": "touch",
                    },
                )
                page.wait_for_function("visualViewport.scale > 1.1")
                expect(zoom).to_have_text("Zoom 100%")
            page.goto(route.replace("index.html", "original.html"))
            expect(status).to_contain_text("4 matching records")
            expect(controls).to_have_count(0)
            page.mouse.click(*event_position(canvas, marks(page)[0]))
            expect(selected.locator("a")).to_be_visible()
            assert "original.html" in page.url
        if text:
            page.goto(
                origin + "/PathwayMech/pages/map.html?grounding=no&from=viewport#main-content"
            )
            expect(status).to_contain_text("9 matching records")
            expect(controls).to_be_visible()
            baseline = marks(page)
            assert len(baseline) == 9
            controls.get_by_role("button", name="Zoom in").press("Enter")
            expect(zoom).to_have_text("Zoom 150%")
            reset.press("Enter")
            assert marks(page) == baseline and page.locator("[data-map-results] > li").count() == 9
        assert not errors, errors
        return {
            "width": width,
            "dpr": dpr,
            "neutral_records": len(initial),
            "text_records": 9 if text else None,
            "mode": "canary" if canary else "matrix",
            "browser": browser.version,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--text-pages", type=Path)
    parser.add_argument("--canary", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    stage(args.output, args.text_pages)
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
                origin = f"http://127.0.0.1:{server.server_port}"
                widths = [(1280, 1)] if args.canary else [(1280, 1), (390, 3), (320, 2)]
                results = [
                    verify(browser, origin, w, dpr, bool(args.text_pages), args.canary)
                    for w, dpr in widths
                ]
        finally:
            server.shutdown()
            worker.join()
    (args.output / "receipt.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results))


if __name__ == "__main__":
    main()
