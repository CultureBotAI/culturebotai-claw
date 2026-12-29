"""CLAW #1554, 2026-12-28. Rebuild the HabitatMech download from saved points.

Input is a published text-map-source directory. Verify its checksums and exact
HTML parity, then optionally stage a fresh copy for local browser checks.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from kg_microbe_governance.artifacts.scripts import embedding_pipeline as pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--stage", type=Path, help="New directory for a local pages/ preview")
    args = parser.parse_args()
    manifest = pipeline.validate_bundle(args.source)
    points = json.loads((args.source / "points.json").read_bytes())
    html = pipeline.render_html("Semantic text map", points, manifest["coverage"]["total"])
    content = html.encode("utf-8")
    if content != (args.source / "index.html").read_bytes():
        raise SystemExit("Regenerated standalone HTML differs from the published download")
    print(f"{len(points)} points, identical HTML, SHA-256 {manifest['files']['index.html']}")
    if args.stage:
        dest = args.stage / "text-map-source"
        dest.mkdir(parents=True, exist_ok=False)
        for name in ("points.json", "manifest.json"):
            shutil.copyfile(args.source / name, dest / name)
        (dest / "index.html").write_bytes(content)
        pipeline.validate_bundle(dest)


if __name__ == "__main__":
    main()
