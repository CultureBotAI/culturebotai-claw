"""Offline, append-only capture of literal commands from frozen native logs.

Purpose/date: preserve used inline source, 2026-11-30; EdgeMech issue228.
Inputs: an explicitly selected directory of copied *rollout.jsonl streams and
one owned workspace. Outputs: PRIVATE source copies, linkage and current file
pins under a new directory. Never evaluates JavaScript, invokes a command,
fetches a source, reconstructs missing source, or certifies scientific results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

COMMAND = re.compile(r'(?<![\w])(?:cmd|"cmd")\s*:\s*("(?:[^"\\]|\\.)*")')
EXEC_CALL = re.compile(r'\btools\.exec_command\s*\(')
DIRECT_LITERAL = re.compile(
    r'\btools\.exec_command\s*\(\s*\{\s*(?:cmd|"cmd")\s*:\s*"(?:[^"\\]|\\.)*"'
)
HEREDOC = re.compile(r"(?m)^python(?:3)? - <<(['\"])([A-Za-z_][A-Za-z_0-9]*)\1[ \t]*\n")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def python_bodies(command: str) -> list[tuple[int, int, bytes]]:
    """Return only literal, quoted-delimiter Python heredocs; no shell expansion."""
    found = []
    for header in HEREDOC.finditer(command):
        end = re.search(r"(?m)^" + re.escape(header[2]) + r"(?:\n|$)", command[header.end():])
        if end is None:
            continue
        stop = header.end() + end.start()
        found.append((header.end(), stop, command[header.end():stop].encode("utf-8")))
    return found


def collect(raw_dir: Path) -> tuple[list[dict], list[dict]]:
    commands, streams = [], []
    for source in sorted(raw_dir.glob("*rollout.jsonl")):
        if source.is_symlink() or not source.is_file():
            raise ValueError("raw stream must be a regular file")
        data = source.read_bytes()
        lines = data.splitlines(keepends=True)
        meta = json.loads(lines[0])
        session_start = meta["timestamp"]
        stream = {"file": source.name, "sha256": digest(data), "bytes": len(data),
                  "session_id": meta["payload"]["id"], "session_start": session_start,
                  "unresolved_exec_calls": [], "trailing_partial_line": False}
        for number, raw in enumerate(lines, 1):
            if not raw.endswith(b"\n"):
                stream["trailing_partial_line"] = True
                continue
            event = json.loads(raw)
            payload = event.get("payload", {})
            # Forked streams contain inherited parent events. Retain the complete
            # raw stream, but extract commands only from this session's own time.
            if event.get("timestamp", "") < session_start:
                continue
            if payload.get("type") != "custom_tool_call" or payload.get("name") != "exec":
                continue
            source_text = payload.get("input", "")
            literals = list(COMMAND.finditer(source_text))
            # These are conservative textual candidates, not a JavaScript parser
            # or execution proof. An unrelated literal must not hide a dynamic call.
            calls = {match.start() for match in EXEC_CALL.finditer(source_text)}
            direct = {match.start() for match in DIRECT_LITERAL.finditer(source_text)}
            if calls - direct or ("exec_command" in source_text and not calls):
                stream["unresolved_exec_calls"].append(
                    {"line": number, "call_id": payload.get("call_id"),
                     "reason": "dynamic_or_unsupported_call_shape_exact_tool_source_retained"})
            for index, match in enumerate(literals, 1):
                command = json.loads(match[1])
                commands.append({"stream": source.name, "line": number,
                                 "timestamp": event["timestamp"], "call_id": payload.get("call_id"),
                                 "command_index": index, "raw_event": raw,
                                 "tool_source": source_text.encode("utf-8"),
                                 "command": command.encode("utf-8"),
                                 "python_bodies": python_bodies(command),
                                 "python_mentioned": "python" in command})
        streams.append(stream)
    if not streams:
        raise ValueError("no explicitly captured rollout streams")
    return streams, commands


def _present(path: Path) -> bool:
    """Count dangling links as markers and propagate inspection failures."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _private_output(raw_dir: Path, workspace: Path, output: Path) -> None:
    if output.parent.resolve(strict=True) != output.parent or _present(output):
        raise ValueError("output must be a new directory under a real existing parent")

    # The leaf is fresh. Compare existing ancestors by identity so that volume
    # aliases and case differences cannot hide an input or explicit worktree.
    explicit = [Path(os.environ[key]).resolve(strict=True)
                for key in ("GIT_WORK_TREE", "GIT_DIR") if os.environ.get(key)]
    for parent in output.parents:
        if parent.samefile(raw_dir) or parent.samefile(workspace):
            raise ValueError("private capture must be outside both inputs")
        # Reject whole checkouts (including ignored paths), gitfiles, bare
        # repositories and detached worktree metadata without running Git.
        metadata = _present(parent / "HEAD") and (
            _present(parent / "commondir") or (_present(parent / "objects") and _present(parent / "refs"))
        )
        if _present(parent / ".git") or metadata or any(parent.samefile(path) for path in explicit):
            raise ValueError("private capture must be outside Git worktrees and metadata")


def capture(raw_dir: Path, workspace: Path, output: Path) -> dict:
    if any(root.resolve(strict=True) != root or not root.is_dir() for root in (raw_dir, workspace)):
        raise ValueError("input roots must be absolute real directories")
    _private_output(raw_dir, workspace, output)
    streams, commands = collect(raw_dir)
    started = datetime.now(timezone.utc).isoformat()
    # Reading the frozen streams can take time. Recheck immediately before creation.
    _private_output(raw_dir, workspace, output)
    output.mkdir(mode=0o700)
    manifest = {"schema": "native-inline-source-capture/v2", "started_at_utc": started,
                "raw_dir": str(raw_dir), "workspace": str(workspace), "streams": streams,
                "literal_command_candidates": [], "workspace_files": [], "workspace_categories": {},
                "scientific_approval": False,
                "actual_command_execution_established_by_capture": False,
                "execution_replayed": False, "current_file_pins_are_historical_beforeimages": False}

    def retain(name: str, data: bytes) -> dict:
        with (output / name).open("xb") as handle:
            handle.write(data)
        if (output / name).read_bytes() != data:
            raise ValueError("capture readback mismatch")
        return {"file": name, "sha256": digest(data), "bytes": len(data)}

    for index, command in enumerate(commands, 1):
        stem = f"command-{index:04d}"
        row = {key: command[key] for key in ("stream", "line", "timestamp", "call_id", "command_index")}
        row["raw_event"] = retain(stem + ".event.jsonl", command["raw_event"])
        row["tool_source"] = retain(stem + ".exec.js.txt", command["tool_source"])
        row["decoded_command"] = retain(stem + ".shell.txt", command["command"])
        row["python_bodies"] = []
        for number, (start, end, body) in enumerate(command["python_bodies"], 1):
            pin = retain(stem + f".inline-{number:02d}.py.txt", body)
            pin.update({"command_character_start": start, "command_character_end": end})
            row["python_bodies"].append(pin)
        row["python_body_extraction"] = (
            "quoted_literal_heredoc" if row["python_bodies"] else
            "unresolved_exact_command_retained" if command["python_mentioned"] else "not_python")
        row["actual_execution"] = "not_established_from_literal_candidate"
        manifest["literal_command_candidates"].append(row)
    for category in ("inputs", "notes", "outputs", "acquisitions"):
        base = workspace / category
        if base.is_symlink():
            raise ValueError("workspace category must not be a symlink")
        if not base.exists():
            manifest["workspace_categories"][category] = "absent_at_capture"
            continue
        if not base.is_dir():
            raise ValueError("workspace category must be a directory when present")
        manifest["workspace_categories"][category] = "present"
        for path in sorted(base.rglob("*")):
            if path.is_symlink():
                raise ValueError("workspace evidence symlink requires separate handling")
            if path.is_file():
                data = path.read_bytes()
                manifest["workspace_files"].append({"path": str(path.relative_to(workspace)),
                                                    "sha256": digest(data), "bytes": len(data)})
    manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    retain("MANIFEST.json", (json.dumps(manifest, indent=2) + "\n").encode())
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = capture(args.raw_dir, args.workspace, args.output)
    print(json.dumps({"literal_command_candidates": len(result["literal_command_candidates"]), "streams": len(result["streams"]),
                      "python_bodies": sum(len(x["python_bodies"]) for x in result["literal_command_candidates"]),
                      "workspace_file_pins": len(result["workspace_files"])}))


if __name__ == "__main__":
    main()
