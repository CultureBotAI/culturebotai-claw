"""Offline provenance boundaries; no captured command is executed."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).parents[1] / "scripts/adhoc/capture_native_inline_provenance_20261130.py"
SPEC = importlib.util.spec_from_file_location("inline_capture", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_literal_body_preserves_bytes_and_refuses_expanding_delimiter():
    body = "# café\nvalue = '$HOME'\nprint('\\\\n')\n\n"
    command = "python - <<'PY'\n" + body + "PY\n"
    [(start, end, actual)] = MODULE.python_bodies(command)
    assert actual == body.encode("utf-8")
    assert command[start:end].encode("utf-8") == actual
    assert MODULE.python_bodies(command.replace("<<'PY'", "<<PY")) == []
    assert MODULE.python_bodies(command.removesuffix("PY\n")) == []


@pytest.mark.parametrize("missing_category", [None, "notes"])
def test_capture_links_own_commands_without_executing_or_reinventing(tmp_path, missing_category):
    raw, workspace, output = tmp_path / "raw", tmp_path / "work", tmp_path / "capture"
    raw.mkdir()
    workspace.mkdir()
    for category in ("inputs", "notes", "outputs", "acquisitions"):
        if category != missing_category:
            (workspace / category).mkdir()
    (workspace / "outputs/result.json").write_bytes(b'{"partial":true}\n')
    command = "python - <<'PY'\nraise RuntimeError('must never execute')\nPY"
    source = "await tools.exec_command({cmd:" + json.dumps(command) + "});"
    events = [
        {"timestamp": "2026-11-30T19:01:00Z", "payload": {"id": "own-session"}},
        {"timestamp": "2026-11-30T19:00:00Z", "payload": {"type": "custom_tool_call", "name": "exec", "input": source}},
        {"timestamp": "2026-11-30T19:02:00Z", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "own-call", "input": source}},
        {"timestamp": "2026-11-30T19:03:00Z", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "dynamic", "input": "await tools.exec_command({cmd:variable});"}},
    ]
    data = b"".join((json.dumps(x) + "\n").encode() for x in events)
    (raw / "worker-rollout.jsonl").write_bytes(data + b'{"unfinished":')
    result = MODULE.capture(raw, workspace, output)
    assert len(result["literal_command_candidates"]) == 1
    row = result["literal_command_candidates"][0]
    assert row["line"] == 3 and row["call_id"] == "own-call"
    assert (output / row["decoded_command"]["file"]).read_bytes() == command.encode()
    assert (output / row["raw_event"]["file"]).read_bytes() == data.splitlines(keepends=True)[2]
    assert (output / row["python_bodies"][0]["file"]).read_bytes() == b"raise RuntimeError('must never execute')\n"
    assert result["streams"][0]["unresolved_exec_calls"] == [
        {"line": 4, "call_id": "dynamic", "reason": "dynamic_or_unsupported_call_shape_exact_tool_source_retained"}]
    assert row["actual_execution"] == "not_established_from_literal_candidate"
    assert result["streams"][0]["trailing_partial_line"] is True
    assert result["workspace_files"][0]["path"] == "outputs/result.json"
    assert result["workspace_categories"]["notes"] == ("absent_at_capture" if missing_category else "present")
    before = (output / "MANIFEST.json").read_bytes()
    with pytest.raises(ValueError, match="new directory"):
        MODULE.capture(raw, workspace, output)
    assert (output / "MANIFEST.json").read_bytes() == before


def test_unused_and_comment_literals_do_not_hide_dynamic_call(tmp_path):
    source = '// unused cmd:"comment only"\nconst unused = {cmd:"unused object"};\nawait tools.exec_command({cmd:dynamic});'
    events = [
        {"timestamp": "2026-11-30T19:01:00Z", "payload": {"id": "own-session"}},
        {"timestamp": "2026-11-30T19:02:00Z", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "ambiguous", "input": source}},
    ]
    (tmp_path / "worker-rollout.jsonl").write_text("".join(json.dumps(x) + "\n" for x in events))
    streams, candidates = MODULE.collect(tmp_path)
    assert [row["command"] for row in candidates] == [b"comment only", b"unused object"]
    assert streams[0]["unresolved_exec_calls"][0]["call_id"] == "ambiguous"
    assert all(row["tool_source"] == source.encode() for row in candidates)


@pytest.mark.parametrize("kind", ["symlink", "file"])
def test_absent_category_does_not_hide_invalid_existing_entry(tmp_path, kind):
    raw, workspace = tmp_path / "raw", tmp_path / "work"
    raw.mkdir()
    workspace.mkdir()
    for category in ("inputs", "outputs", "acquisitions"):
        (workspace / category).mkdir()
    (raw / "worker-rollout.jsonl").write_text(json.dumps({"timestamp": "2026-11-30T19:01:00Z", "payload": {"id": "own-session"}}) + "\n")
    if kind == "symlink":
        (workspace / "notes").symlink_to(tmp_path / "missing-target")
    else:
        (workspace / "notes").write_bytes(b"not a directory")
    with pytest.raises(ValueError, match="symlink" if kind == "symlink" else "directory"):
        MODULE.capture(raw, workspace, tmp_path / "capture")


def test_archived_cli_writes_nothing(tmp_path):
    raw, work = tmp_path / "raw", tmp_path / "work"
    raw.mkdir()
    work.mkdir()
    stream = raw / "sample-rollout.jsonl"
    stream.write_text('{"timestamp":"01","payload":{"id":"synthetic"}}\n')
    output = tmp_path / "capture"

    def snapshot():
        return {p.relative_to(tmp_path): p.read_bytes() if p.is_file() else None
                for p in tmp_path.rglob("*")}

    before = snapshot()
    former_args = ["--raw-dir", raw, "--workspace", work, "--output", output]
    for args in (former_args, [], ["--help"], ["--apply", *former_args]):
        result = subprocess.run([sys.executable, "-I", "-B", SOURCE, *args], cwd=tmp_path,
                                capture_output=True, text=True, timeout=10)
        assert snapshot() == before
        assert result.returncode == 1 and not result.stdout
        assert result.stderr == "Historical record only. See native_inline_provenance_20261130.md.\n"
