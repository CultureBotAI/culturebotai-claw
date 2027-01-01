"""The public dashboard's safe rendering boundary and browser-independent logic."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from kg_microbe_site import check_site

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "progress"


def test_progress_page_contract(tmp_path: Path) -> None:
    """Resolve deployment-relative assets at the built root, not source paths."""
    shutil.copytree(SITE, tmp_path / "site")
    # Runtime data is supplied by the publisher, not a checked-in fake snapshot.
    data = tmp_path / "site" / "data"
    data.mkdir(exist_ok=True)
    (data / "progress.json").write_text("{}\n")
    findings = check_site(tmp_path / "site")
    assert findings == [], [(finding.code, finding.detail) for finding in findings]


def test_progress_presentation_contract() -> None:
    node = shutil.which("node")
    if not node:
        if os.environ.get("CI"):
            pytest.fail("Node is required to check the progress dashboard in CI")
        pytest.skip("Node is not installed")
    subprocess.run(
        [node, str(ROOT / "tests" / "progress_site_harness.mjs"), str(SITE / "model.mjs")],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )


def test_browser_reader_accepts_real_v2_collector_output(tmp_path: Path, monkeypatch) -> None:
    from test_progress_model import add_closure, collect, runtime, save_ledger
    from test_progress_publish import builder

    node = shutil.which("node")
    if not node:
        if os.environ.get("CI"):
            pytest.fail("Node is required to check the progress dashboard in CI")
        pytest.skip("Node is not installed")
    root, ledger = runtime(tmp_path, stage=7)
    ledger.update(parent_version="2.0.0", cycle_versions={"1": "2.0.0"})
    for stage in range(1, 7):
        add_closure(root, ledger, stage=stage)
    save_ledger(root, ledger)
    history, snapshot = collect(root)
    monkeypatch.setattr(builder, "read_remote", lambda: ("a" * 40, {"history": history, "snapshot": snapshot}))
    source = tmp_path / "source"
    source.mkdir()
    data = tmp_path / "built" / "data"
    builder.build(source, data.parent)
    snapshot = json.loads((data / "progress.json").read_text())
    publication = json.loads((data / "publication.json").read_text())
    assert publication["public_repositories"] == [
        {key: repo[key] for key in ("key", "name", "github_url")} for repo in snapshot["repositories"]
    ]
    subprocess.run([node, str(ROOT / "tests/progress_site_harness.mjs"),
                    str(SITE / "model.mjs"), str(data / "progress.json"), str(data / "publication.json")],
                   check=True, capture_output=True, text=True)


def test_progress_dynamic_content_has_no_html_interpolation() -> None:
    script = (SITE / "app.mjs").read_text()
    assert "innerHTML" not in script
    assert "outerHTML" not in script
    assert "insertAdjacentHTML" not in script
    assert "textContent" in script
    assert "exclusionLabel(repo)" in script
    assert 'new URL("data/progress.json", import.meta.url)' in script
