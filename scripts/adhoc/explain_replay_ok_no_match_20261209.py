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
from typing import NoReturn

# Invalid UTF-8 carried by surrogateescape, or an unpaired JSON Unicode escape.
_SURROGATE = re.compile(r"[\ud800-\udfff]")


def read_selection(path: str) -> dict[tuple[str, str], tuple[str, str]]:
    """Select replay rows, keeping filenames and malformed field values private."""
    required = {"gate_verdict", "replay", "record", "location", "quote_sha256", "cache_sha256"}
    wanted = {}
    number = 0

    def lines(stream):
        # Check decoding on each physical line, even when the text stream
        # reads ahead or the CSV reader joins quoted multiline fields.
        nonlocal number
        for number, line in enumerate(stream, 1):
            if _SURROGATE.search(line):
                raise ValueError
            yield line

    try:
        with open(path, newline="", encoding="utf-8", errors="surrogateescape") as stream:
            rows = csv.DictReader(lines(stream), delimiter="\t", strict=True)
            fields = rows.fieldnames or ()
            if len(fields) != len(set(fields)) or not required.issubset(fields):
                raise ValueError
            for row in rows:
                if None in row or any(row[field] is None for field in required):
                    raise ValueError
                if row["gate_verdict"] == "OK" and row["replay"] == "no_match":
                    key = row["record"], row["location"]
                    if key in wanted:
                        raise SystemExit("duplicate replay item")
                    wanted[key] = row["quote_sha256"], row["cache_sha256"]
    except OSError:
        raise SystemExit("pairs: cannot read replay TSV") from None
    except (csv.Error, ValueError):
        raise SystemExit(f"pairs: invalid TSV at line {number or 1}") from None
    return wanted


def pairs(args: argparse.Namespace) -> None:
    """Claw environment: the gate-OK pairs the replay found no match for."""
    if not stat.S_ISFIFO(os.fstat(sys.stdout.fileno()).st_mode):
        raise SystemExit("pairs requires a pipe to the explain stage")

    from yaml import YAMLError

    from kg_microbe_evidence import CAPABILITY, EvidenceConfig
    from kg_microbe_evidence.replay import collect
    from kg_microbe_fleet import load_fleet_manifest
    from plugins.repository_settings import RepositoryTarget

    try:
        mech = load_fleet_manifest().mechs.get(args.mech)
        if mech is None:
            raise SystemExit("pairs: unknown Mech")
        capability = mech.capability(CAPABILITY)
        if capability is None or not capability.is_enabled:
            raise SystemExit("pairs: evidence validation is not enabled")
        config = EvidenceConfig.from_settings(capability.settings)
        target = RepositoryTarget(mech.key, Path(args.root).expanduser().resolve(), mech.github)
        try:
            target.open()
        except IndexError:  # GitPython reads line zero of an empty .git/commondir.
            raise SystemExit("pairs: cannot read checkout") from None
        wanted = read_selection(args.tsv)
        report, found, _ = collect(target.path, mech.record_globs, config)
    except (OSError, ValueError, RuntimeError, YAMLError):
        raise SystemExit("pairs: cannot read checkout") from None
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

    fields = ("record", "location", "quote", "source")
    for number, line in enumerate(sys.stdin.buffer, 1):
        try:
            item = json.loads(line.decode("utf-8"))
            if not isinstance(item, dict) or any(
                not isinstance(item.get(k), str) or _SURROGATE.search(item[k]) for k in fields
            ):
                raise ValueError
        except (ValueError, RecursionError):
            raise SystemExit(f"explain: invalid JSON pair at line {number}") from None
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


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse may include private values in the text of a usage error.
        self.exit(2, "replay explanation: invalid arguments (see --help)\n")


if __name__ == "__main__":
    parser = _Parser(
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
        parser.exit(2, "--show-private-text requires the explain stage\n")
    if arguments.stage == "pairs" and not (arguments.mech and arguments.root and arguments.tsv):
        parser.exit(2, "pairs requires --mech, --root and --tsv\n")
    try:
        # Both stages exchange UTF-8 JSON lines regardless of the terminal encoding.
        sys.stdout.reconfigure(encoding="utf-8")
        (pairs if arguments.stage == "pairs" else explain)(arguments)
    except (OSError, ImportError):
        raise SystemExit(f"{arguments.stage}: cannot access input or dependencies") from None
