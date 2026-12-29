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
            {
                **b,
                "id": "b2",
                "x": 0.76,
                "label": "Appendix",
                "page": "b2.html",
                "metadata": {**b["metadata"], "theme": "Light"},
            },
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
    # Keep the direct/crowded canary small. A second route exercises a return
    # to page two of a longer native list with the same viewer and source frame.
    paged = pages / "paged"
    shutil.copytree(directory, paged)
    expanded = data["points"] + [
        {**a, "id": f"entry-{i}", "page": "a.html", "x": 0.05, "y": 0.05} for i in range(22)
    ]
    payload = {
        **data,
        "points": expanded,
        "coverage": dict.fromkeys(data["coverage"], len(expanded)),
    }
    raw = json.dumps(payload).encode()
    (paged / "coordinates.json").write_bytes(raw)
    entry = {**entries["sets"][0], "sha256": hashlib.sha256(raw).hexdigest()}
    (paged / "index.json").write_text(json.dumps({**entries, "sets": [entry]}))
    legacy = pages / "legacy"
    legacy.mkdir()
    (legacy / "index.html").write_text(host.read_text())
    coverage = dict.fromkeys(data["coverage"], 1)
    raw = json.dumps(
        {
            "format_version": 1,
            "set_id": "legacy",
            "modality": "text",
            "entity_type": "record",
            "coverage": coverage,
            "points": [["r", 0, 0]],
        }
    ).encode()
    (legacy / "coordinates.json").write_bytes(raw)
    legacy_set = {
        "id": "legacy",
        "label": "Legacy",
        "status": "ready",
        "entity_type": "record",
        "modality": "text",
        "path": "coordinates.json",
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    (legacy / "index.json").write_text(
        json.dumps({"format_version": 1, "sets": [legacy_set], "default_set": "legacy"})
    )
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


def check_return(page, link, cached):
    destination = link.get_attribute("href")
    link.press("Enter")
    expect(page).to_have_url(destination)
    page.go_back()
    expect(link).to_be_focused()
    assert page.evaluate("window.mapPersisted") is cached
    assert page.evaluate("history.state?.clawMapReturn == null")
    expect(page.locator("[data-map-hover]")).to_be_empty()


def wheel_up(page, canvas):
    # CDP reports different CSS pixel deltas at high device scale. Compare
    # against the event actually delivered by Chromium on this surface.
    canvas.evaluate("""c => {window.receivedWheel = null; c.addEventListener('wheel',
      e => window.receivedWheel = [e.deltaY, e.deltaMode], {once:true, passive:true});}""")
    page.mouse.wheel(0, -60)
    page.wait_for_function("Array.isArray(window.receivedWheel)")
    delta, mode = page.evaluate("window.receivedWheel")
    assert delta < 0 and mode == 0
    value = f"Zoom {round(100 * 1.15 ** (-delta / 60))}%"
    expect(page.locator("[data-map-zoom]")).to_have_text(value)
    return value


def check_gestures(page, canvas, reset, initial):
    # One 60 px wheel delta and fifteen 4 px deltas have the same magnitude.
    # Use the browser event path for fractional/line/page units; Playwright's
    # physical mouse wheel accepts only CSS-pixel deltas.
    for count, mode in [(1, 0), (15, 0), (1, 1), (1, 2)]:
        point = event_position(canvas, initial[0])
        before = canvas.bounding_box()
        canvas.evaluate(
            """(c, [n, mode, x, y]) => {
          const unit = mode === 1 ? parseFloat(getComputedStyle(c).fontSize) : mode === 2 ? c.clientHeight : 1;
          for(let i=0;i<n;i++) c.dispatchEvent(new WheelEvent('wheel', {cancelable:true,
            clientX:x, clientY:y, deltaY:-60/(n*unit), deltaMode:mode}));
        }""",
            [count, mode, *point],
        )
        expect(page.locator("[data-map-zoom]")).to_have_text("Zoom 115%")
        after = canvas.bounding_box()
        assert before == after, (page.viewport_size, count, mode, before, after)
        distance = math.dist(marks(page)[0], initial[0])
        assert distance < 1, (
            page.viewport_size,
            count,
            mode,
            distance,
            point,
            before,
            after,
            initial[0],
            marks(page)[0],
        )
        reset.press("Enter")
    # Use a real drag, but a neutral enclosing page prevents the secondary
    # button from opening an operating-system context menu during the chord.
    canvas.evaluate("c=>c.addEventListener('contextmenu', e=>e.preventDefault(), {once:true})")
    point = event_position(canvas, initial[0])
    page.mouse.move(*point)
    page.mouse.down()
    page.mouse.move(point[0] + 8, point[1] + 6)
    wheel_up(page, canvas)
    before = marks(page)[0]
    page.mouse.move(point[0] + 12, point[1] + 8)
    assert math.dist(marks(page)[0], [before[0] + 4, before[1] + 2]) < 1
    page.mouse.down(button="right")
    page.mouse.up(button="left")
    held = marks(page)
    page.mouse.move(point[0] + 28, point[1] + 16)
    assert marks(page) == held
    page.mouse.up(button="right")
    reset.press("Enter")
    point = event_position(canvas, initial[0])
    page.mouse.move(*point)
    page.mouse.down()
    page.mouse.move(point[0] + 20, point[1] + 7)
    canvas.dispatch_event(
        "pointerdown", {"pointerType": "touch", "pointerId": 29, "isPrimary": False}
    )
    page.mouse.up()
    assert page.url.split("?")[0].endswith("index.html")
    reset.press("Enter")
    assert canvas.evaluate("c=>getComputedStyle(c).userSelect") == "none"


def verify(browser, origin, width, dpr, text, canary, cached=False):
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
          addEventListener('pageshow', e => window.mapPersisted = e.persisted);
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
        assert len(initial) == 4 and 0 < math.dist(initial[1], initial[2]) < 12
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
        zoom_at_open = wheel_up(page, canvas)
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
        assert page.evaluate("window.mapPersisted") is cached
        assert page.evaluate("history.state?.clawMapReturn == null")
        expect(hover).to_be_empty()
        expect(zoom).to_have_text(zoom_at_open)
        assert math.dist(marks(page)[0], moved) < 1
        reset = controls.get_by_role("button", name="Reset viewport")
        reset.press("Enter")
        expect(reset).to_be_focused()
        assert marks(page) == initial and page.url == route
        if not canary:
            check_gestures(page, canvas, reset, initial)
            page.locator("[data-map-color]").select_option("theme")
            expect(page.locator("[data-map-legend]")).to_contain_text("Light")
            page.mouse.move(*event_position(canvas, initial[1]))
            expect(hover).to_have_text("Notes (b) · 2 nearby points. Click to choose.")
            page.mouse.move(*event_position(canvas, initial[2]))
            expect(hover).to_have_text("Appendix (b2) · 2 nearby points. Click to choose.")
            # Move farther than the 12 px tolerance from both crowded centers.
            x, y = event_position(canvas, initial[1])
            page.mouse.move(x, y - 14)
            expect(hover).to_be_empty()
            for index, expected in [(1, ["b", "b2"]), (3, ["many"])]:
                page.mouse.click(*event_position(canvas, initial[index]))
                assert (
                    selected.locator("[data-map-point]").evaluate_all(
                        "els => els.map(e=>e.dataset.mapPoint)"
                    )
                    == expected
                )
                assert page.url.split("?")[0] == route.split("?")[0]
                if index == 1:
                    check_return(page, selected.locator('[data-map-point="b2"] a'), cached)
            selected.locator("summary").press("Enter")
            assert selected.locator("a").evaluate_all(
                "els=>els.map(e=>new URL(e.href).pathname.split('/').at(-1))"
            ) == ["a.html", "b.html"]
            check_return(page, selected.locator("a").last, cached)
            for label, expected in [("Zoom in", "Zoom 800%"), ("Zoom out", "Zoom 50%")]:
                button = controls.get_by_role("button", name=label)
                for _ in range(12):
                    if button.get_attribute("aria-disabled") == "true":
                        break
                    button.press("Enter")
                expect(zoom).to_have_text(expected)
                expect(button).to_have_attribute("aria-disabled", "true")
                expect(page.locator("[data-map-viewport-status]")).to_contain_text("imum zoom")
            reset.press("Enter")
            for direction, axis, sign in [
                ("right", 0, -1),
                ("left", 0, 1),
                ("up", 1, 1),
                ("down", 1, -1),
            ]:
                controls.get_by_role("button", name="Pan " + direction).press("Enter")
                assert (marks(page)[0][axis] - initial[0][axis]) * sign > 0
                expect(page.locator("[data-map-viewport-status]")).to_contain_text(
                    "20% " + direction
                )
                reset.press("Enter")
                expect(page.locator("[data-map-viewport-status]")).to_have_text(
                    "Viewport centered. Zoom 100%."
                )
            controls.get_by_role("button", name="Zoom in").press("Enter")
            page.get_by_role("searchbox").fill("Intro")
            expect(status).to_contain_text("1 matching record")
            expect(zoom).to_have_text("Zoom 150%")
            reset.press("Enter")
            expect(status).to_contain_text("1 matching record")
            page.get_by_role("searchbox").fill("")
            assert source_order == page.locator("[data-map-results] > li").evaluate_all(
                "els => els.map(e=>e.dataset.mapPoint)"
            )
            if phone:
                page.touchscreen.tap(*event_position(canvas, initial[0]))
                page.wait_for_url("**/a.html")
                page.go_back()
                expect(selected.locator("a")).to_be_focused()
                assert canvas.evaluate("c=>getComputedStyle(c).touchAction") == "auto"
                point = event_position(canvas, initial[0])
                client = context.new_cdp_session(page)
                before_scroll = page.evaluate("scrollY")
                remaining = page.evaluate(
                    "document.scrollingElement.scrollHeight - innerHeight - scrollY"
                )
                assert max(before_scroll, remaining) > 10
                client.send(
                    "Input.synthesizeScrollGesture",
                    {
                        "x": point[0],
                        "y": point[1],
                        "yDistance": 95 if before_scroll > remaining else -95,
                        "gestureSourceType": "touch",
                    },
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
            page.goto(origin + "/Mech/pages/legacy/index.html")
            expect(status).to_contain_text("1 matching record")
            expect(controls).to_be_hidden()
            page.goto(route.replace("/documents/index", "/paged/index"))
            expect(status).to_contain_text("26 matching records")
            controls.get_by_role("button", name="Zoom in").press("Enter")
            page.get_by_role("button", name="Next").press("Enter")
            second_page = page.locator("[data-map-results] > li").first
            row_id = second_page.get_attribute("data-map-point")
            check_return(page, second_page.locator("a"), cached)
            expect(second_page).to_have_attribute("data-map-point", row_id)
            expect(zoom).to_have_text("Zoom 150%")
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
            "bfcache": cached,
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
                if not args.canary:
                    with playwright.chromium.launch(
                        channel="chrome", ignore_default_args=["--disable-back-forward-cache"]
                    ) as cached:
                        results.append(verify(cached, origin, 1280, 1, False, False, cached=True))
        finally:
            server.shutdown()
            worker.join()
    (args.output / "receipt.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results))


if __name__ == "__main__":
    main()
