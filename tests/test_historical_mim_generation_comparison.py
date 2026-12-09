"""Adversarial finite controls for the November/December diagnostic readback (#1389)."""

import importlib.util
import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts/adhoc"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location(
    "historical_mim_comparison", SCRIPTS / "compare_historical_mim_generation_1389.py"
)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def inventory(root, pin):
    anchors = {f"{root}/{repo}/{suffix}": "anchor" for repo, suffix in replay.ANCHORS.items()}
    owner = f"{root}/mim/data/ingredients/mapped/Recorded.yaml"
    return replay.Inventory(
        {
            "source_inputs": [
                {"path": name, "sha256": value} for name, value in {**anchors, owner: pin}.items()
            ]
        }
    ), owner


def test_relocation_requires_the_same_captured_leaf_and_fragment():
    old, a = inventory("/first", "source")
    new, b = inventory("/second", "source")
    changed, c = inventory("/third", "changed")

    def row(locator):
        return {"subject_id": "MIM:1", "source_refs": json.dumps([locator]), "token": "name"}

    def compare(locator, values):
        return replay.row_delta(
            [row(a + "#synonyms[2]")], [row(locator)], lambda r: r["subject_id"], (old, values)
        )

    assert len(compare(b + "#synonyms[2]", new)["verified_path_only_rows"]) == 1
    for locator, values in (
        (b + "#synonyms[3]", new),
        (c + "#synonyms[2]", changed),
        (b + ".txt#synonyms[2]", new),
    ):
        result = compare(locator, values)
        assert result["row_differences"] and not result["verified_path_only_rows"]


def test_none_is_a_real_source_state_and_changed_row_is_recoverable():
    assert replay.dictionary_delta({"previously_missing": None}, {"new_missing": None}) == {
        "previously_missing": {"before": None, "after": None, "change": "removed"},
        "new_missing": {"before": None, "after": None, "change": "added"},
    }
    before, after = {"id": "MIM:1", "predicate": "exact"}, {"id": "MIM:1", "predicate": "broad"}
    delta = replay.row_delta([before], [after], lambda r: r["id"])
    assert delta["row_differences"][0]["fields"]["predicate"] == {
        "before": "exact",
        "after": "broad",
        "change": "changed",
    }


def test_byte_level_relocation_excludes_unrelated_serialization_changes():
    before, old = inventory("/before", "same")
    after, new = inventory("/after", "same")
    header = b"subject_id\ttoken_key\tsource_refs\n"

    def sidecar(ref):
        return header + ('MIM:1\tlabel\t"[""' + ref + '""]"\n').encode()

    original, updated = sidecar(old + "#name"), sidecar(new + "#name")
    _, cols, rows = replay.tsv(original)
    _, _, next_rows = replay.tsv(updated)
    delta = replay.row_delta(
        rows, next_rows, lambda row: (row["subject_id"], row["token_key"]), (before, after)
    )
    assert replay.physical_relocation(cols, rows, next_rows, delta, original, updated)
    assert not replay.physical_relocation(
        cols, rows, next_rows, delta, original, updated.replace(b"\n", b"\r\n")
    )


def test_authenticate_the_replayed_physical_files(tmp_path):
    files = []
    for role, name in replay.FILES.items():
        path = tmp_path / name
        path.write_bytes(role.encode())
        files.append({"path": str(path), "role": role, "sha256": replay.digest(path.read_bytes())})
    _, member = inventory(str(tmp_path), "native")
    inputs = [
        {"path": str(tmp_path / repo / end), "sha256": "anchor"}
        for repo, end in replay.ANCHORS.items()
    ]
    inputs.append({"path": member, "sha256": "native"})
    manifest = tmp_path / "generation.json"
    value = {
        "identity_mode": "stable",
        "external_sssom_validation": "passed",
        "source_inputs": inputs,
        "artifacts": files,
    }
    manifest.write_bytes(replay.encoded(value))
    fingerprint = replay.digest(manifest.read_bytes())
    assert replay.physical(manifest, fingerprint)[2]["sssom"] == b"sssom"
    (tmp_path / "suppressed_aliases.tsv").write_text("substituted")
    with pytest.raises(ValueError, match="Physical native product"):
        replay.physical(manifest, fingerprint)


@pytest.mark.parametrize(("case", "field"), [("retired", "invalid_tokens"), ("held", "hold")])
def test_cas_identical_requires_original_scientific_authority(case, field):
    original = {
        "request": {"reviews": ["primary", "skeptic"]},
        "content": {
            "entries": [
                {
                    "entry_id": "retired",
                    "action": "RETIRE_INVALID_CAS",
                    "invalid_tokens": [{"field": "other", "token": "CAS:111-11-1"}],
                },
                {
                    "entry_id": "held",
                    "action": "RETAIN_INVALID_CAS_WITHHOLD",
                    "hold": {"reason": "original volume-limited evidence"},
                },
            ]
        },
    }
    altered = deepcopy(original)
    if case == "retired":
        altered["content"]["entries"][0]["invalid_tokens"][0]["token"] = "CAS:222-22-2"
    else:
        altered["content"]["entries"][1]["hold"]["reason"] = "a different scientific reason"
    outcomes = [{"case": "held"}, {"case": "retired"}]
    result = replay.cas_comparison(original, altered, outcomes, outcomes)
    assert not result["identical"] and not result["complete_reviewed_claims_match"]
    assert result["historical_request_matches"] and result["native_proof_differences"] == [
        "content"
    ]
    assert set(result["entry_differences"][case]) == {field}


def test_native_boolean_and_nested_request_types_do_not_equal_zero():
    proof = {"sha256": replay.CAS_REQUEST, "scientific_approval_added": 0}
    with pytest.raises(ValueError, match="Different historical CAS request or scientific scope"):
        replay.cas_accounting({"cas_dispositions": proof}, [])
    before = {
        "request": {"accepted": False},
        "content": {"entries": [{"entry_id": "held", "hold": {"accepted": False}}]},
    }
    after = {
        "request": {"accepted": 0},
        "content": {"entries": [{"entry_id": "held", "hold": {"accepted": 0}}]},
    }
    result = replay.cas_comparison(before, after, [], [])
    assert (
        not result["identical"]
        and not result["historical_request_matches"]
        and not result["complete_reviewed_claims_match"]
    )
    assert result["native_proof_differences"] == ["content", "request"]
    assert result["entry_differences"]["held"]["hold"]["change"] == "changed"
