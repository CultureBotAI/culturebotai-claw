"""Check shared content-strip geometry and keyboard selectors (CLAW #1433, 2026-12-12).

Input: canonical CLAW sources or --release pointing to a pinned flat vendor directory.
Output: desktop and phone assertion results for native controls and all four states.
Run with uv run --no-project --with playwright python scripts/adhoc/check_record_facet_layout.py.
"""

import argparse
import json
import runpy
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path)
    parser.add_argument("--channel", default="chrome")
    args = parser.parse_args()
    source = args.release or root / "src/kg_microbe_browser"
    css = (source if args.release else source / "assets") / "record-facets.css"
    facets_class = runpy.run_path(str(source / "facets.py"))["Facets"]
    profile = json.loads((root / "tests/fixtures/content_facets.json").read_text())["profile"]
    facets = facets_class(profile)
    vectors = [code * len(profile["features"]) for code in "+-?/"]
    content = "".join(f"<p>{facets.strip(vector)}</p>" for vector in vectors)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel)
        for width in (1280, 320):
            for colors in ("none", "active"):
                page = browser.new_page(viewport={"width": width, "height": 800}, forced_colors=colors)
                page.set_content(
                    '<meta name="viewport" content="width=device-width"><style>'
                    + 'body { font: 16px Arial, sans-serif }' + css.read_text() + "</style>"
                    + facets.controls(facets.counts(vectors)) + facets.legend() + content
                )
                controls = page.get_by_role("combobox")
                expect(controls).to_have_count(3)
                page.keyboard.press("Tab")
                expect(page.get_by_role("combobox", name="Linked sources")).to_be_focused()
                page.keyboard.press("r")
                expect(controls.first).to_have_value("present")
                page.keyboard.press("Tab")
                expect(page.get_by_role("combobox", name="Figure & caption")).to_be_focused()
                expect(page.get_by_role("img", name="Linked sources: Not assessed.", exact=False)).to_have_count(1)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                geometry = page.locator(".mech-content-strip").evaluate_all(
                    """strips => strips.map(s => Array.from(s.children, cell => {
                      const box = cell.getBoundingClientRect();
                      return [box.left, box.width];
                    }))"""
                )
                assert all(row == geometry[0] for row in geometry[1:]), (width, colors, geometry)
                page.close()
                print(f"{width}px, forced colors {colors}: accessible labels, keyboard controls and aligned slots")
        browser.close()


if __name__ == "__main__":
    main()
