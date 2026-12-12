"""Common static and sharded facets must display and match identical states."""

import json
import subprocess
from pathlib import Path

import pytest

from kg_microbe_browser.facets import Facets, refresh, verify

HERE = Path(__file__).parent
ROOT = HERE.parent
FIXTURE = HERE / "fixtures/content_facets.json"


def test_full_index_and_static_markup_agree_across_renderers():
    fixture = json.loads(FIXTURE.read_text())
    profile = fixture["profile"]
    facets = Facets(profile)
    rows = [row for shard in fixture["shards"] for row in shard]
    vectors = [row["vector"] for row in rows]
    counts = facets.counts(vectors)
    matches = []
    for query in fixture["queries"]:
        accepts = facets.matching(query["selection"])
        ids = [row["id"] for row in rows if accepts(row["vector"])]
        assert ids == query["ids"]
        matches.append(ids)
    assert counts["figure"] == dict(present=1, missing=1, unassessed=1, inapplicable=1)
    strips = [facets.strip(vector) for vector in vectors]
    assert 'aria-label="Linked sources: Recorded. Figure &amp; caption: Not assessed.' in strips[0]
    assert 'aria-hidden="true"' in strips[0] and "&lt;notes&gt;" in strips[0]
    controls = facets.controls(counts, ["notes", "sources"])
    assert controls.index('data-content-filter="sources"') < controls.index('data-content-filter="notes"')
    assert '<option value="unassessed">' not in controls
    assert '<option value="inapplicable">Inapplicable (1)' in controls
    js = subprocess.check_output(["node", HERE / "content_facets.cjs", FIXTURE], text=True)
    assert json.loads(js) == dict(counts=counts, matches=matches, legend=facets.legend(),
                                  controls=controls, strips=strips)


def test_missing_vector_or_unknown_constraint_cannot_become_a_known_negative():
    facets = Facets(json.loads(FIXTURE.read_text())["profile"])
    for vector in ("", "--", "--!", None):
        with pytest.raises(ValueError):
            facets.matching({"figure": "missing"})(vector)
    with pytest.raises(ValueError):
        facets.matching({"sources": "perhaps"})
    with pytest.raises(ValueError):
        facets.matching({"missing-key": "missing"})


def test_verify_refresh_and_retry_against_an_immutable_commit(tmp_path):
    import shutil

    checkout = tmp_path / "claw"
    package = checkout / "src/kg_microbe_browser"
    package.mkdir(parents=True)
    (package / "assets").mkdir()
    source = ROOT / "src/kg_microbe_browser"
    shutil.copyfile(source / "facets.py", package / "facets.py")
    for name in ("record-facets.js", "record-facets.css", "record-facets-release.json"):
        shutil.copyfile(source / "assets" / name, package / "assets" / name)
    git = ["git", "-C", str(checkout)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "src"], check=True)
    subprocess.run([*git, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "fixture"], check=True)
    revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dest = tmp_path / "native/scripts/claw_facets"
    refresh(checkout, revision, dest)
    assert verify(dest) == revision
    (package / "facets.py").write_text("uncommitted")
    refresh(checkout, revision, dest)
    assert (dest / "facets.py").read_bytes() == (source / "facets.py").read_bytes()
    with pytest.raises(ValueError):
        refresh(checkout, "main", dest)
    (dest / "foreign.txt").write_text("keep me")
    with pytest.raises(ValueError):
        refresh(checkout, revision, dest)
    assert (dest / "foreign.txt").read_text() == "keep me"
    assert verify(dest) == revision
    (dest / "record-facets.css").write_text("changed")
    with pytest.raises(ValueError):
        verify(dest)
