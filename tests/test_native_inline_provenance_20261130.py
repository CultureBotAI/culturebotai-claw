"""Offline provenance boundaries; no captured command is executed."""

import importlib.util
import json
import subprocess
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


@pytest.fixture
def capture_inputs(tmp_path):
    raw, workspace = tmp_path / "raw", tmp_path / "work"
    raw.mkdir()
    (workspace / "outputs").mkdir(parents=True)
    events = [
        {"timestamp": "01", "payload": {"id": "fixture"}},
        {"timestamp": "02", "payload": {"type": "custom_tool_call", "name": "exec",
                                        "input": 'tools.exec_command({cmd:"fixture"})'}},
    ]
    (raw / "fixture-rollout.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events))
    return raw, workspace


@pytest.mark.parametrize("where", ["raw", "raw-subdir", "workspace", "outputs", "case-alias"])
def test_capture_refuses_either_input_before_creating_output(capture_inputs, where):
    raw, workspace = capture_inputs
    (raw / "nested").mkdir()
    parent = {"raw": raw, "raw-subdir": raw / "nested", "workspace": workspace,
              "outputs": workspace / "outputs", "case-alias": workspace.with_name("WORK")}[where]
    if where == "case-alias" and not parent.exists():
        pytest.skip("case-sensitive volume")
    output = parent / "capture"
    with pytest.raises(ValueError, match="outside both inputs"):
        MODULE.capture(raw, workspace, output)
    assert not output.exists()


@pytest.mark.parametrize("kind", ["checkout", "gitfile", "ignored", "metadata", "bare", "broken-marker"])
def test_capture_refuses_git_storage_before_creating_output(capture_inputs, tmp_path, kind):
    raw, workspace = capture_inputs
    root = tmp_path / "repository"
    if kind == "broken-marker":
        root.mkdir()
        (root / ".git").symlink_to(tmp_path / "absent")
    else:
        options = {"bare": ["--bare"], "gitfile": ["--separate-git-dir", str(tmp_path / "metadata")]}
        subprocess.run(["git", "init", "-q", *options.get(kind, []), str(root)], check=True)
    parent = root / ".git" if kind == "metadata" else root / "nested"
    parent.mkdir(exist_ok=True)
    if kind == "ignored":
        (root / ".gitignore").write_text("nested/\n")
    output = parent / "private"
    with pytest.raises(ValueError, match="outside Git"):
        MODULE.capture(raw, workspace, output)
    assert not output.exists()


def test_private_sibling_named_like_input_is_allowed(capture_inputs, tmp_path):
    raw, workspace = capture_inputs
    output = tmp_path / "work-private"
    manifest = MODULE.capture(raw, workspace, output)
    assert output.stat().st_mode & 0o777 == 0o700
    assert not manifest["workspace_files"]
    assert len(manifest["literal_command_candidates"]) == 1
    assert (output / "command-0001.shell.txt").read_bytes() == b"fixture"


def test_capture_refuses_explicit_work_tree_without_git_marker(capture_inputs, tmp_path, monkeypatch):
    raw, workspace = capture_inputs
    root = tmp_path / "detached"
    root.mkdir()
    metadata = tmp_path / "repository"
    subprocess.run(["git", "init", "--bare", "-q", str(metadata)], check=True)
    monkeypatch.setenv("GIT_DIR", str(metadata))
    monkeypatch.setenv("GIT_WORK_TREE", str(root))
    output = root / "private"
    with pytest.raises(ValueError, match="outside Git"):
        MODULE.capture(raw, workspace, output)
    assert not output.exists()


def test_refuse_before_collecting_private_events(capture_inputs, monkeypatch):
    raw, workspace = capture_inputs
    output = workspace / "outputs" / "capture"
    monkeypatch.setattr(MODULE, "collect", lambda _: pytest.fail("read events before checking output"))
    with pytest.raises(ValueError, match="outside both inputs"):
        MODULE.capture(raw, workspace, output)
    assert not output.exists()


def test_git_marker_appearing_during_collection_stops_publication(capture_inputs, tmp_path, monkeypatch):
    raw, workspace = capture_inputs
    parent = tmp_path / "private"
    parent.mkdir()
    output = parent / "capture"
    collect = MODULE.collect

    def add_checkout(directory):
        result = collect(directory)
        (parent / ".git").mkdir()
        return result

    monkeypatch.setattr(MODULE, "collect", add_checkout)
    with pytest.raises(ValueError, match="outside Git"):
        MODULE.capture(raw, workspace, output)
    assert not output.exists()
