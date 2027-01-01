#!/usr/bin/env python3
"""Explain gate-OK quotes that linkml-reference-validator 0.10.0 does not match, 2026-12-09.

Written for the evidence replay in PR #1402, hardened for #1410. For
each item the replay TSV marks gate `OK` -> `no_match`, it reports the quote's
bracketed spans, the quote parts 0.10.0 fails on (normalized, truncated), and
whether each failing part is still a plain substring of the normalized abstract,
which means only the whole-word rule rejected it.

Pipe pairs directly to explain. The first stage emits raw quotes and abstracts
only to a pipe. The explanation contains quote fragments, including bracketed
spans, and must stay private. The example uses linkml-reference-validator 0.10.0.

    uv run python scripts/adhoc/explain_replay_ok_no_match_20261209.py pairs \\
        --mech habitatmech --root MECH_CHECKOUT --tsv OUT/evidence_replay_habitatmech.tsv \\
      | uv run --isolated --no-project --with linkml-reference-validator==0.10.0 \\
        python -I scripts/adhoc/explain_replay_ok_no_match_20261209.py explain

Inputs: a Mech checkout (origin identity verified) and that Mech's replay TSV.
Output: one JSON object per explained item on stdout.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import stat
import sys
from pathlib import Path


def pairs(args: argparse.Namespace) -> None:
    """Claw environment: the gate-OK pairs the replay found no match for."""
    if not stat.S_ISFIFO(os.fstat(sys.stdout.fileno()).st_mode):
        raise SystemExit("pairs requires a pipe to the explain stage")

    from kg_microbe_evidence import CAPABILITY, EvidenceConfig
    from kg_microbe_evidence.replay import collect
    from kg_microbe_fleet import load_fleet_manifest
    from plugins.repository_settings import RepositoryTarget

    mech = load_fleet_manifest().mechs[args.mech]
    capability = mech.capability(CAPABILITY)
    assert capability is not None and capability.is_enabled
    config = EvidenceConfig.from_settings(capability.settings)
    target = RepositoryTarget(mech.key, Path(args.root).expanduser().resolve(), mech.github)
    target.open()
    with open(args.tsv, newline="", encoding="utf-8") as stream:
        wanted = {}
        for row in csv.DictReader(stream, delimiter="\t"):
            if row["gate_verdict"] == "OK" and row["replay"] == "no_match":
                key = row["record"], row["location"]
                if key in wanted:
                    raise SystemExit("duplicate replay item")
                wanted[key] = row["quote_sha256"], row["cache_sha256"]
    report, found, _ = collect(target.path, mech.record_globs, config)
    selected = []
    for pair in found:
        row = report["results"][pair.id]
        key = row["record"], row["location"]
        if key in wanted:
            if row["verdict"] != "OK" or wanted.pop(key) != (row["quote_sha256"], row["cache_sha256"]):
                raise SystemExit("replay verdict or hashes changed")
            selected.append((key, pair))
    if wanted:
        raise SystemExit("replay item no longer available")
    for (record, location), pair in selected:
        print(json.dumps({"record": record, "location": location, "quote": pair.quote, "source": pair.source}))


def explain(_args: argparse.Namespace) -> None:
    """Validator environment: why 0.10.0 rejects each pair."""
    from importlib.metadata import version

    if version("linkml-reference-validator") != "0.10.0":
        raise SystemExit("explain requires linkml-reference-validator 0.10.0")

    from linkml_reference_validator.matching import split_supporting_text
    from linkml_reference_validator.validation.supporting_text_validator import (
        SupportingTextValidator,
    )

    for line in sys.stdin:
        item = json.loads(line)
        quote = item["quote"]
        source = SupportingTextValidator.normalize_text(item["source"])
        failing = []
        for part in split_supporting_text(quote):
            normalized = SupportingTextValidator.normalize_text(part)
            if not SupportingTextValidator.contains_words(normalized, source):
                failing.append({"normalized_part": normalized[:120],
                                "plain_substring": normalized in source})
        print(json.dumps({"record": item["record"], "location": item["location"],
                          "bracket_spans": re.findall(r"\[.*?\]", quote),
                          "ellipsis": ".." in quote, "failing_parts": failing}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("stage", choices=["pairs", "explain"])
    parser.add_argument("--mech")
    parser.add_argument("--root")
    parser.add_argument("--tsv")
    arguments = parser.parse_args()
    (pairs if arguments.stage == "pairs" else explain)(arguments)
