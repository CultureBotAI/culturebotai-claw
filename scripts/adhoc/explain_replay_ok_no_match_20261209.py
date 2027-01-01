#!/usr/bin/env python3
"""Explain gate-OK quotes that linkml-reference-validator 0.10.0 does not match, 2026-12-09.

Written for the evidence replay in PR #1402, hardened for #1410. For
each item the replay TSV marks gate `OK` -> `no_match`, it reports the quote's
bracket positions and part counts. Each failing part has a zero-based index,
normalized length and a flag indicating whether the whole-word rule alone
rejected it. Bracket offsets are zero-based character ranges in the original
quote, with the end excluded.

Pipe pairs directly to a trusted explain process. The first stage sends raw
quotes and abstracts through the pipe. Only use explain --show-private-text
for private inspection of bracketed spans and truncated normalized parts.
The example uses linkml-reference-validator 0.10.0.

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


def explain(args: argparse.Namespace) -> None:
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
        brackets = list(re.finditer(r"\[.*?\]", quote))
        parts = split_supporting_text(quote)
        failing = []
        for index, part in enumerate(parts):
            normalized = SupportingTextValidator.normalize_text(part)
            if not SupportingTextValidator.contains_words(normalized, source):
                failure: dict[str, object] = {
                    "part_index": index,
                    "normalized_length": len(normalized),
                    "plain_substring": normalized in source,
                }
                if args.show_private_text:
                    failure["normalized_part"] = normalized[:120]
                failing.append(failure)
        result = {
            "record": item["record"],
            "location": item["location"],
            "bracket_count": len(brackets),
            "bracket_positions": [match.span() for match in brackets],
            "ellipsis": ".." in quote,
            "part_count": len(parts),
            "failing_part_count": len(failing),
            "failing_parts": failing,
        }
        if args.show_private_text:
            result["bracket_spans"] = [match.group() for match in brackets]
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        allow_abbrev=False,
        epilog="Pipe pairs directly to a trusted explain process. The pipe carries raw quotes and "
               "abstracts. By default explain reports counts, zero-based part indices, bracket "
               "character ranges (end excluded), normalized lengths and substring flags.",
    )
    parser.add_argument("stage", choices=["pairs", "explain"])
    parser.add_argument("--mech")
    parser.add_argument("--root")
    parser.add_argument("--tsv")
    parser.add_argument(
        "--show-private-text", action="store_true",
        help="For explain only. Print literal bracketed spans and the first 120 characters of "
             "each normalized failing part. Keep this output private.",
    )
    arguments = parser.parse_args()
    if arguments.show_private_text and arguments.stage != "explain":
        parser.error("--show-private-text requires the explain stage")
    (pairs if arguments.stage == "pairs" else explain)(arguments)
