"""Match quotes with linkml-reference-validator inside its own environment.

Run by `kg_microbe_evidence.replay` as `python -I replay_worker.py VERSION` in a
separate uv environment whose only requested package is the validator. What
that environment can import is recorded, not assumed. The worker reads one JSON
object per line on stdin, `{"id", "reference", "quote", "source"}`, and writes
one per line on stdout: first a header naming the installed validator version,
the matching settings it ran with, the Python version, and every distribution
on its import path with its version; then `{"id", "found", "reason"}` for each
input line. No quote or source text is written back.

Matching goes through `SupportingTextValidator.find_text_in_reference` with
the validator's default configuration, the public method that compares a quote
with text already in hand. `validate()` is never called, because it looks the
reference up through the validator's fetcher.

`block_network()` makes the listed calls raise: creating a socket with
`socket.socket` or `_socket.socket`; `connect`, `connect_ex`, `sendto` and
`sendmsg` on a `socket.socket`, including one made before the block; and the
name lookups in `LOOKUPS` in both `socket` and `_socket`. `run()` calls it
before importing the validator. It covers libraries that reach the network
through those calls, such as urllib, http.client and requests. It does not
cover the raw socket class, `socket.SocketType` (the same class as
`_socket.SocketType`), from which a socket can still be made and connected; nor
native code or a child process that opens a connection itself.

The file imports nothing from claw: under `-I` its own directory is not on the
import path, so it cannot pick up the claw package it ships in.
"""

from __future__ import annotations

import _socket
import json
import platform
import re
import socket
import sys
from importlib.metadata import distributions, version
from typing import Any

DISTRIBUTION = "linkml-reference-validator"
# Settings that change what find_text_in_reference accepts; recorded as run.
MATCH_SETTINGS = (
    "literal_bracket_patterns",
    "min_excerpt_length",
    "max_excerpt_length",
    "max_excerpt_part_length",
)
# Reason codes for a quote the matcher did not find, keyed by the start of the
# validator's message. The message itself embeds quote text, so only the code
# leaves this process.
REASONS = (
    ("Text part not found as substring", "part_not_found"),
    ("Text part occurs only inside longer words", "inside_longer_word"),
    ("Text part is not within any one figure label", "across_figure_labels"),
    ("Supporting text is empty", "no_quoted_text"),
    ("Query is empty", "no_quoted_text"),
    ("Supporting text is too short", "too_short"),
    ("Supporting text contiguous part is too long", "part_too_long"),
    ("Supporting text is too long", "too_long"),
    ("Reference has no content", "no_source_text"),
)


# Name lookups refused in both `socket` and `_socket`.
LOOKUPS = ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo")
# Calls that address a peer from a socket that already exists.
PEER_CALLS = ("connect", "connect_ex", "sendto", "sendmsg")


class WorkerError(RuntimeError):
    """The worker cannot produce a trustworthy answer for every input."""


def _refuse(*args: object, **kwargs: object) -> Any:
    raise OSError("network access is disabled in the replay worker")


def block_network() -> None:
    """Make the listed calls that create sockets, address peers or look names up raise."""
    for module in (socket, _socket):
        for name in LOOKUPS:
            setattr(module, name, _refuse)
    setattr(_socket, "socket", _refuse)
    socket.socket.__init__ = _refuse  # type: ignore[assignment, method-assign]
    for name in PEER_CALLS:
        setattr(socket.socket, name, _refuse)


def installed_distributions() -> dict[str, str]:
    """Every distribution on the import path, by normalized name, with its version.

    Where a name occurs twice, the first on the path wins, as it does for imports.
    """
    found: dict[str, str] = {}
    for distribution in distributions():
        name = re.sub(r"[-_.]+", "-", distribution.metadata["Name"] or "").lower()
        if name and name not in found:
            found[name] = distribution.version
    return dict(sorted(found.items()))


def reason(found: bool, message: str | None) -> str:
    if found:
        return "match"
    for prefix, code in REASONS:
        if (message or "").startswith(prefix):
            return code
    return "other"


def run(expected_version: str, lines: list[str]) -> list[dict[str, Any]]:
    installed = version(DISTRIBUTION)
    if installed != expected_version:
        raise WorkerError(f"{DISTRIBUTION} {installed} is installed; expected {expected_version}")
    block_network()
    from linkml_reference_validator.models import ReferenceContent, ReferenceValidationConfig
    from linkml_reference_validator.validation.supporting_text_validator import (
        SupportingTextValidator,
    )

    config = ReferenceValidationConfig()
    validator = SupportingTextValidator(config)
    settings = {name: getattr(config, name, None) for name in MATCH_SETTINGS}
    output: list[dict[str, Any]] = [
        {"validator": DISTRIBUTION, "version": installed, "settings": settings,
         "python": platform.python_version(), "python_implementation": platform.python_implementation(),
         "distributions": installed_distributions()}]
    seen: set[int] = set()
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            pair = json.loads(line)
            identifier, reference = pair["id"], pair["reference"]
            quote, source = pair["quote"], pair["source"]
        except (ValueError, KeyError, TypeError) as exc:
            raise WorkerError(f"input line {number} is not a replay pair") from exc
        if (not isinstance(identifier, int) or identifier in seen
                or not all(isinstance(v, str) for v in (reference, quote, source))):
            raise WorkerError(f"input line {number} is not a replay pair")
        seen.add(identifier)
        match = validator.find_text_in_reference(
            quote,
            ReferenceContent(reference_id=reference, content=source, content_type="abstract_only"),
        )
        found = bool(match.found)
        output.append({"id": identifier, "found": found, "reason": reason(found, match.error_message)})
    return output


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: replay_worker.py EXPECTED_VERSION < pairs.jsonl", file=sys.stderr)
        return 2
    try:
        output = run(args[0], sys.stdin.read().splitlines())
    except WorkerError as exc:
        print(f"replay worker: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write("".join(json.dumps(row, sort_keys=True) + "\n" for row in output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
