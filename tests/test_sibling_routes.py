"""Exercise the advisory sibling report without contacting any site."""

import gzip
import json
from unittest.mock import patch

import pytest

from kg_microbe_fleet import load_fleet_manifest
from kg_microbe_site.__main__ import main


def report(site, capsys, *options):
    assert main(["siblings", "--mech", "cmmmech", "--site", str(site), *options]) == 0
    return capsys.readouterr().out


def test_offline_routes_and_grouping(tmp_path, capsys):
    (tmp_path / "ore.html").write_text(
        """
        <a href="https://culturebotai.github.io/CultureMech/app/browser.html?q=iron">media</a>
        <a href="/TaxonMech/pages/taxon.html?id=NCBITaxon%3A316">taxon</a>
        <a href='/TraitMech/pages/traits/ecology/free_living.html'>trait</a>
        <a href="/CMMMech/local.html">self</a>
        <a href="https://example.org/OtherMech/">elsewhere</a>
        <a href="https://culturebotai.github.io/mechs/">suite</a>
        <!-- <a href="/GoneMech/">old layout</a> -->
        <script>const example = '<a href="/GoneMech/">';</script>
        <a href="/HabitatMech/browse.html?q=copper">bad path</a>
        <a href="//culturebotai.github.io/HabitatMech/browse.html?q=zinc">same fault</a>
        <a href="/CommunityMech/?q=zinc">search ignored by the landing page</a>
        <a href="/UnknownMech/">unknown</a>
        """
    )
    with patch("http.client.HTTPSConnection.request") as request:
        out = report(tmp_path, capsys)
        request.assert_not_called()
    assert "7 sibling links" in out
    assert "3 suspect patterns" in out
    assert "2\tunknown route\t/HabitatMech/browse.html?q=" in out
    assert "ignored search\t/CommunityMech/?q=" in out
    assert "unknown Mech\t/UnknownMech/" in out
    assert "ore.html" in out


@pytest.mark.parametrize(
    "address",
    [
        "CultureMech/app/browser.html#q=iron",
        "CommunityMech/browser.html?q=NCBITaxon%3A7",
        "MediaIngredientMech/browser.html?search=iron",
        "PathwayMech/pages/browse.html?q=",
        "TaxonMech/pages/taxon.html?id=NCBITaxon:abc",
        "TaxonMech/taxa/NCBITaxon_7.html",
        "AntibioticMech/pages/antimicrobial_unspecified/drug.html",
        "proteintraitsmech/browse.html?q=kinase#record=PF30666",
        "TraitMech/pages/index.html?q=iron",
    ],
)
def test_unusable_handoff(tmp_path, capsys, address):
    (tmp_path / "a.html").write_text(f'<a href="/{address}">link</a>')
    assert "1 suspect pattern" in report(tmp_path, capsys)


def test_live_once_per_pattern_including_success(tmp_path, capsys):
    (tmp_path / "index.html").write_text(
        "".join(
            f'<a href="/{site}?q={word}">link</a>'
            for site in ("CommunityMech/browser.html", "TraitMech/browse.html")
            for word in ("iron", "zinc")
        )
    )
    with patch("kg_microbe_site.siblings.probe", side_effect=["HTTP 200", "HTTP 404"]) as get:
        out = report(tmp_path, capsys, "--live")
    assert get.call_count == 2
    assert "HTTP 200" in out and "HTTP 404" in out
    assert "1 suspect pattern" in out


def test_taxon_shards_and_record_routes(tmp_path, capsys):
    details = tmp_path / "taxon-details"
    details.mkdir()
    for number in (7, 316):
        with gzip.open(details / f"{number}.json.gz", "wt") as f:
            json.dump(
                {
                    f"NCBITaxon:{number}": {
                        "html": f'<a href="/CultureMech/browser.html?q={number}">media</a>'
                    }
                },
                f,
            )
    (tmp_path / "index.html").write_text(
        '<a href="/proteintraitsmech/browse.html#record=PF30666">trait</a>'
        '<a href="/DUFMech/index.html?q=PF03235#families">family</a>'
        '<a href="/EdgeMech/index.html?id=urn:kg-microbe:occurrence:v1:abc#detail">edge</a>'
        '<a href="/CultureMech/pages/normalized/002706.html">medium</a>'
    )
    out = report(tmp_path, capsys)
    assert "6 sibling links" in out and "1 suspect pattern" in out
    assert "2\tunknown route" in out and "NCBITaxon:" in out
    with gzip.open(details / "broken.json.gz", "wt") as f:
        f.write("{")
    assert main(["siblings", "--mech", "taxonmech", "--site", str(tmp_path)]) == 2
    assert "broken.json.gz" in capsys.readouterr().err


def test_routes_cover_the_fleet():
    from kg_microbe_site.siblings import routes

    assert set(routes()) == {
        mech.github.split("/")[1] for mech in load_fleet_manifest().mechs.values()
    }


def test_directory_links_filters_and_relative_handoffs(tmp_path, capsys):
    (tmp_path / "index.html").write_text(
        '<a href="../TraitMech/pages/browse.html?kind=all&amp;q=copper">trait</a>'
        '<a href="https://culturebotai.github.io/EdgeMech/?q=iron">edges</a>'
        '<a href="https://culturebotai.github.io/proteintraitsmech/browse.html#q=iron">proteins</a>'
        '<a href="/NaturalProductMech/pages/alkaloids/biotin.html">product</a>'
        '<a href="/AntibioticMech/pages/antibacterial/albomycin-%CE%B41.html">antibiotic</a>'
        '<a href="/PathwayMech/pages/records/WikiPathways_WP5060.html">pathway</a>'
        '<a href="/CultureMech/app/index.html">home</a>'
        '<a href="/TraitMech/">other home</a>'
        '<a href="https://culturebotai.github.io">root</a>'
    )
    out = report(tmp_path, capsys)
    assert "8 sibling links" in out and "0 suspect patterns" in out


def test_unknown_record_paths_group_and_live_200_does_not_excuse_them(tmp_path, capsys):
    (tmp_path / "record.html").write_text(
        '<a href="/TaxonMech/taxa/NCBITaxon_7.html">seven</a>'
        '<a href="/TaxonMech/taxa/NCBITaxon_316.html">316</a>'
    )
    with patch("kg_microbe_site.siblings.probe", return_value="HTTP 200") as get:
        out = report(tmp_path, capsys, "--live")
    get.assert_called_once()
    assert "2\tunknown route" in out and "1 suspect pattern" in out


def test_empty_site_is_not_a_clean_report(tmp_path, capsys):
    assert main(["siblings", "--mech", "cmmmech", "--site", str(tmp_path)]) == 2
    assert "No built pages" in capsys.readouterr().err


def test_query_word_comes_from_the_route_table(tmp_path, capsys):
    rule = {"OtherMech": {"search": "browse.html?term={query}"}}
    (tmp_path / "search.html").write_text(
        '<a href="/OtherMech/browse.html?term=iron">works</a>'
        '<a href="/OtherMech/browse.html?q=iron">ignored</a>'
    )
    with patch("kg_microbe_site.siblings.routes", return_value=rule):
        out = report(tmp_path, capsys)
    assert "1 suspect pattern" in out
    assert "ignored search\t/OtherMech/browse.html?q=" in out


def test_different_missing_pages_do_not_coalesce(tmp_path, capsys):
    (tmp_path / "broken.html").write_text(
        '<a href="/TraitMech/pages/wrong.html">one</a><a href="/TraitMech/pages/other.html">two</a>'
    )
    assert "2 suspect patterns" in report(tmp_path, capsys)
