"""Real, offline Git materialization with the production no-lazy-fetch guard."""

import hashlib
import os
import select
import selectors
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from kg_microbe_governance import automatic_fleet_component as component
from kg_microbe_governance import private_scaleup_audit as manual
from kg_microbe_governance.artifacts.scripts.check_vendored_sync import (
    Artifact,
    Consumer,
    GovernanceManifest,
    _git_environment,
)


def fixture_git(root, *arguments):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *arguments],
        cwd=root,
        env=_git_environment(),
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()


@pytest.fixture
def local_public_remote(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    fixture_git(source, "init", "--template=", "--initial-branch=main")
    payloads = {
        "scripts/.vendored_canon_ref": b"a" * 40 + b"\n",
        "scripts/payload.py": b"# reviewed protected payload\n",
        "src/publicmech/candidate.txt": b"candidate lane payload\n",
        "corpus/unrequested.txt": b"unrelated scientific fixture\n",
    }
    for name, raw in payloads.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    fixture_git(source, "add", ".")
    fixture_git(
        source, "-c", "user.name=Offline fixture", "-c",
        "user.email=fixture@example.invalid", "commit", "-m", "offline fixture",
    )
    head = fixture_git(source, "rev-parse", "HEAD")
    remote = tmp_path / "remote.git"
    fixture_git(tmp_path, "clone", "--bare", str(source), str(remote))
    # The server really supports filters. Reintroducing blob:none must fail,
    # rather than passing because a local clone silently ignored the filter.
    fixture_git(remote, "config", "uploadpack.allowFilter", "true")
    consumer = Consumer("publicmech", "CultureBotAI/PublicMech", "src/publicmech")
    protected_artifact = Artifact(
        "protected", "canonical/payload.py", "scripts/payload.py", (),
        hashlib.sha256(payloads["scripts/payload.py"]).hexdigest(), 0o644,
    )
    candidate_artifact = Artifact(
        "candidate", "canonical/candidate.txt", "{package_path}/candidate.txt", (),
        hashlib.sha256(payloads["src/publicmech/candidate.txt"]).hexdigest(), 0o644,
    )
    protected = GovernanceManifest(
        "CultureBotAI/culturebotai-claw", "scripts/.vendored_canon_ref",
        {consumer.key: consumer}, (protected_artifact,),
    )
    candidate = replace(protected, artifacts=(protected_artifact, candidate_artifact))
    return remote, head, payloads, {"protected": protected, "candidate": candidate}


def install_local_transport(monkeypatch, remote, *, metadata_change=None, force_filtered=False):
    """Inject only metadata and one exact clone URL; every Git command is real."""
    metadata_calls, commands = [], []

    class Metadata:
        def __init__(self, allowed):
            assert allowed == {"CultureBotAI/PublicMech"}

        def get(self, name):
            assert name == "CultureBotAI/PublicMech"
            metadata_calls.append(name)
            return {
                "full_name": name, "private": False, "default_branch": "main",
                **(metadata_change or {}),
            }

    original_git = component.git
    original_run = component._run_git

    def route(root, *arguments):
        if arguments[0] == "clone":
            assert arguments[-2] == "https://github.com/CultureBotAI/PublicMech.git"
            arguments = (*arguments[:-2], remote.as_uri(), arguments[-1])
            if force_filtered:
                # Negative-only fixture: a promisor clone has missing objects.
                # A reachable source must not allow implicit hydration to pass.
                arguments = (
                    "clone", "--filter=blob:none",
                    *(arg for arg in arguments[1:] if not arg.startswith("--filter=")),
                )
        return original_git(root, *arguments)

    def observed_run(command, *arguments, **kwargs):
        assert command[0] == "git"
        assert kwargs["env"]["GIT_NO_LAZY_FETCH"] == "1"
        assert kwargs["env"]["GIT_NO_REPLACE_OBJECTS"] == "1"
        commands.append(tuple(command))
        return original_run(command, *arguments, **kwargs)

    monkeypatch.setattr(component, "PublicRepositoryMetadata", Metadata)
    monkeypatch.setattr(component, "git", route)
    monkeypatch.setattr(component, "_run_git", observed_run)
    return metadata_calls, commands


@pytest.mark.parametrize("timeouts", [0, 1, 2])
def test_real_public_clone_materializes_both_lanes_without_lazy_fetch(
    tmp_path, monkeypatch, local_public_remote, timeouts, capsys,
):
    remote, head, payloads, values = local_public_remote
    metadata, commands = install_local_transport(monkeypatch, remote)
    monkeypatch.setenv("CLAW_AUDIT_START", str(component.time.monotonic()))
    workspace = tmp_path / "clones"
    run = component._run_git
    attempts = []

    def interrupt(command, **kwargs):
        if "clone" in command:
            assert kwargs["timeout"] == 180
            target = Path(command[-1])
            assert target.parent == workspace and target not in attempts
            attempts.append(target)
            if len(attempts) <= timeouts:
                target.mkdir(exist_ok=True)
                (target / "partial").touch()
                raise subprocess.TimeoutExpired(["secret"], 180, output=b"secret", stderr=b"secret")
        return run(command, **kwargs)

    monkeypatch.setattr(component, "_run_git", interrupt)
    if timeouts == 2:
        with pytest.raises(subprocess.TimeoutExpired) as failure:
            component.clone_public(None, workspace, values)
        assert component.failure_stage(failure.value, "") == "public_clone"
    else:
        roots = component.clone_public(None, workspace, values)
    assert len(attempts) == min(2, timeouts + 1)
    assert all((p / "partial").exists() for p in attempts[:timeouts])
    diagnostic = capsys.readouterr().err
    assert diagnostic.count("repository=CultureBotAI/PublicMech ") == timeouts
    assert diagnostic.count("elapsed_ms=") == timeouts
    assert "secret" not in diagnostic and str(workspace) not in diagnostic
    if timeouts == 2:
        return
    target = roots["publicmech"]
    assert target == attempts[-1]
    assert set(roots) == {"publicmech"}
    assert metadata == ["CultureBotAI/PublicMech"]
    assert sum("clone" in command for command in commands) == 1
    assert component.git(target, "rev-parse", "HEAD") == head
    assert component.git(target, "rev-parse", "refs/remotes/origin/main") == head
    for name, raw in payloads.items():
        if name.startswith("corpus/"):
            assert not (target / name).exists()
        else:
            assert (target / name).read_bytes() == raw
            blob = component.git(target, "rev-parse", "HEAD:" + name)
            expected = hashlib.sha1(
                b"blob " + str(len(raw)).encode() + b"\0" + raw
            ).hexdigest()
            assert blob == expected
    assert component.git(target, "status", "--porcelain=v1", "--untracked-files=all") == ""


@pytest.mark.parametrize(
    "metadata_change",
    [{"private": True}, {"full_name": "Other/Repository"}, {"default_branch": "other"},
     {"visibility": "private"}, {"visibility": "internal"}],
)
def test_unverified_public_metadata_never_starts_git(
    tmp_path, monkeypatch, local_public_remote, metadata_change,
):
    remote, _, _, values = local_public_remote
    _, commands = install_local_transport(
        monkeypatch, remote, metadata_change=metadata_change,
    )
    with pytest.raises(manual.AuditError, match="source_unverified"):
        component.clone_public(None, tmp_path / "refused", values)
    assert commands == []


@pytest.mark.parametrize("launch", [0, 2, 2.5])
def test_retry_charges_launch_to_the_same_deadline(
    tmp_path, monkeypatch, local_public_remote, launch,
):
    remote, head, _, values = local_public_remote
    install_local_transport(monkeypatch, remote)
    monkeypatch.setenv("CLAW_AUDIT_START", "0")
    now = 717.6
    monkeypatch.setattr(component.time, "monotonic", lambda: now)
    run = component._run_git
    popen = subprocess.Popen
    select_events = selectors.DefaultSelector.select
    attempts, waits = [], []

    def start(*args, **kwargs):
        nonlocal now
        child = popen(*args, **kwargs)
        now += launch
        return child

    def transfer(selector, timeout=None):
        nonlocal now
        if not waits:
            now += 0.85
        waits.append(timeout)
        return select_events(selector, timeout)

    def retry(command, **kwargs):
        nonlocal now
        if "clone" not in command:
            return run(command, **kwargs)
        attempts.append(command[-1])
        if len(attempts) == 1:
            now += 180  # 2.4 seconds of the whole job's transfer allowance remain.
            raise subprocess.TimeoutExpired(command, 180)
        with monkeypatch.context() as patch:
            patch.setattr(subprocess, "Popen", start)
            patch.setattr(selectors.DefaultSelector, "select", transfer)
            return run(command, **kwargs)

    monkeypatch.setattr(component, "_run_git", retry)
    if launch:
        with pytest.raises(subprocess.TimeoutExpired) as error:
            component.clone_public(None, tmp_path / "retry", values)
        assert component.failure_stage(error.value, "") == "public_clone"
        assert bool(waits) == (launch < 2.4)
    else:
        roots = component.clone_public(None, tmp_path / "retry", values)
        assert component.git(roots["publicmech"], "rev-parse", "HEAD") == head
    assert len(attempts) == len(set(attempts)) == 2


def test_final_clone_cannot_retry_past_job_budget(monkeypatch, tmp_path, local_public_remote):
    remote, _, _, values = local_public_remote
    install_local_transport(monkeypatch, remote)
    monkeypatch.setenv("CLAW_AUDIT_START", "0")
    now = 895  # Setup and earlier consumers have spent all but five seconds.
    monkeypatch.setattr(component.time, "monotonic", lambda: now)
    attempts = []

    def timeout(command, **kwargs):
        nonlocal now
        attempts.append(kwargs["timeout"])
        now += kwargs["timeout"]
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(component, "_run_git", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        component.clone_public(None, tmp_path / "clones", values)
    assert attempts == [5]


@pytest.mark.parametrize("stage", ["file", "producer", "metadata"])
def test_transfer_alarm_stops_at_first_address(tmp_path, monkeypatch, local_public_remote, stage):
    addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (n, 0)) for n in ("first", "second")]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: addresses)
    attempts = []

    def connect(sock, address):
        attempts.append(address)
        if len(attempts) == 1:
            # Expire the installed timer inside the real socket fallback loop.
            alarm = signal.getsignal(signal.SIGALRM)
            assert callable(alarm)
            alarm(signal.SIGALRM, None)
        raise OSError("unexpected address fallback")

    monkeypatch.setattr(socket.socket, "connect", connect)
    if stage == "producer":
        monkeypatch.setenv("CLAW_AUDIT_START", str(time.monotonic() - 415))
    with pytest.raises(manual.AuditError) as caught:
        if stage == "metadata":
            component.clone_public(None, tmp_path / "clones", local_public_remote[-1])
        else:
            manual.public_source(manual.CANONICAL_MANIFEST_PATH, "a" * 40)
    assert attempts == [addresses[0][-1]]
    assert caught.value.code == "source_unverified"


@pytest.fixture(params=["native", "no_waitid"] if hasattr(os, "waitid") else ["no_waitid"])
def waitid_support(request, monkeypatch):
    if request.param == "no_waitid":
        monkeypatch.delattr(os, "waitid", raising=False)


@pytest.mark.parametrize("stop", ["TERM", "KILL", "cancel"])
def test_stopped_clone_cannot_leave_a_helper(tmp_path, stop, monkeypatch, waitid_support):
    """Exercise an actual Git upload helper in the clone's group, without any network."""
    helper = tmp_path / "probe-upload"
    helper.write_text(
        "#!/bin/sh\n"
        + ("" if stop == "cancel" else "exec 2>/dev/null\n")
        + 'exec 3>"$PROBE/events"\n'
        'echo $$ > "$PROBE/started"\n'
        'sleep 1\n'
        'echo survived >&3\n'
    )
    helper.chmod(0o755)
    monkeypatch.setenv("PROBE", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    # Run the audit in a disposable caller so cancellation cannot signal pytest.
    script = """
import os, subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from kg_microbe_governance import automatic_fleet_component as component
if sys.argv[2] == "fallback" and hasattr(os, "waitid"):
    del os.waitid
try:
    component.git(Path.cwd(), "clone", "--upload-pack=exec probe-upload",
                  Path.cwd().as_uri(), "destination")
except subprocess.CalledProcessError as error:
    print(error.returncode)
"""
    src = Path(component.__file__).parents[1]
    mode = "native" if hasattr(os, "waitid") else "fallback"
    os.mkfifo(tmp_path / "events")
    events = os.open(tmp_path / "events", os.O_RDONLY | os.O_NONBLOCK)
    try:
        with subprocess.Popen(
            [sys.executable, "-X", f"pycache_prefix={tmp_path / 'cache'}", "-c", script,
             str(src), mode],
            cwd=tmp_path, stdout=subprocess.PIPE,
        ) as caller:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    group = os.getpgid(int((tmp_path / "started").read_text()))
                    break
                except (OSError, ValueError):
                    time.sleep(0.01)
            else:
                pytest.fail("upload helper never started")
            assert group not in (os.getpgrp(), caller.pid)
            if stop == "cancel":
                caller.terminate()
            else:
                os.kill(group, signal.Signals["SIG" + stop])
            output, _ = caller.communicate(timeout=10)
            if stop != "cancel":
                assert output.strip() == str(-signal.Signals["SIG" + stop]).encode()
            else:
                assert caller.returncode in (-signal.SIGTERM, 128 + signal.SIGTERM)
        # EOF proves that the helper lost its open descriptor. A surviving
        # helper writes a byte first, even when neither Git pipe stayed open.
        assert select.select([events], [], [], 5)[0]
        assert os.read(events, 64) == b""
    finally:
        os.close(events)


def test_clone_timeout_stops_transport_helper(monkeypatch, tmp_path, waitid_support):
    helper = tmp_path / "git-remote-auditprobe"
    helper.write_text(
        '#!/bin/sh\necho $$ > "$PROBE/started"\nsleep 2\ntouch "$PROBE/survived"\n'
    )
    helper.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("PROBE", str(tmp_path))
    monkeypatch.setattr(manual, "transfer_remaining", lambda budget: 1)
    read_git = component._read_git
    killpg = os.killpg
    started = tmp_path / "started"
    children = []
    helper_groups = []
    signals = []

    def after_start(child, *args, **kwargs):
        # Observe group membership even on slow starts. Pass the original
        # deadline through so an already expired clone is stopped immediately.
        children.append(child)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                helper_groups.append(os.getpgid(int(started.read_text())))
                break
            except (OSError, ValueError):
                time.sleep(0.01)
        return read_git(child, *args, **kwargs)

    def checked_kill(group, sig):
        assert group == children[0].pid and group != os.getpgrp()
        killpg(group, sig)
        signals.append((group, sig))

    monkeypatch.setattr(component, "_read_git", after_start)
    monkeypatch.setattr(os, "killpg", checked_kill)
    with pytest.raises(subprocess.TimeoutExpired):
        component.git(tmp_path, "clone", "auditprobe::fixture", "attempt")
    child, = children
    assert helper_groups == [child.pid]
    assert signals == [(child.pid, signal.SIGKILL)]
    assert child.returncode == -signal.SIGKILL
    time.sleep(1.5)
    assert not (tmp_path / "survived").exists()


def test_existing_clone_workspace_is_preserved(
    tmp_path, monkeypatch, local_public_remote,
):
    remote, _, _, values = local_public_remote
    metadata, commands = install_local_transport(monkeypatch, remote)
    workspace = tmp_path / "owned"
    workspace.mkdir()
    retained = workspace / "evidence.txt"
    retained.write_bytes(b"unique evidence")
    with pytest.raises(FileExistsError):
        component.clone_public(None, workspace, values)
    assert retained.read_bytes() == b"unique evidence"
    assert metadata == commands == []


def test_real_clone_failure_returns_no_materialized_checkout(
    tmp_path, monkeypatch, local_public_remote,
):
    _, _, _, values = local_public_remote
    _, commands = install_local_transport(monkeypatch, tmp_path / "missing.git")
    workspace = tmp_path / "failed"
    with pytest.raises(subprocess.CalledProcessError):
        component.clone_public(None, workspace, values)
    assert len(commands) == 1
    assert not (workspace / "publicmech/scripts/payload.py").exists()


@pytest.mark.parametrize("exit_code", [128, -signal.SIGKILL])
@pytest.mark.parametrize("refused", [False, True])
def test_failed_clone_with_inherited_stderr_is_not_retried(
    tmp_path, monkeypatch, local_public_remote, capsys, refused, waitid_support, exit_code,
):
    run = component._run_git

    def hold_stderr(command, **kwargs):
        # A helper keeps stderr open after either an ordinary Git failure or
        # an earlier SIGKILL. Neither exit was caused by timeout cleanup.
        if exit_code == -signal.SIGKILL:
            return run(["sh", "-c", "sleep 2 >/dev/null & kill -KILL $$"], **kwargs)
        return run(["sh", "-c", 'sleep 2 >/dev/null & exec "$@"', "probe", *command], **kwargs)

    monkeypatch.setattr(component, "_run_git", hold_stderr)
    _, commands = install_local_transport(monkeypatch, tmp_path / "missing.git")
    monkeypatch.setenv("CLAW_AUDIT_START", str(time.monotonic()))
    monkeypatch.setattr(manual, "transfer_remaining", lambda budget: 1)
    killpg = os.killpg
    groups = []

    popen = subprocess.Popen
    children = []

    def record_child(*args, **kwargs):
        child = popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", record_child)

    def cleanup(group, sig):
        assert group != os.getpgrp()
        # Polling or waiting for failed Git first would release the group leader's PID.
        assert children[-1].pid == group and children[-1].returncode is None
        groups.append(group)
        if refused:
            raise PermissionError("group signal refused")
        killpg(group, sig)

    monkeypatch.setattr(os, "killpg", cleanup)
    with pytest.raises(subprocess.CalledProcessError) as failure:
        component.clone_public(None, tmp_path / "failed", local_public_remote[-1])
    assert failure.value.returncode == exit_code
    assert len(commands) == len(groups) == 1
    assert "public_clone_timeout" not in capsys.readouterr().err


@pytest.mark.parametrize("disposition", ["ignored", "handler", "other-waiter"])
def test_child_reaper_refused_before_launch(tmp_path, monkeypatch, disposition):
    def reap(*_):
        pytest.fail("unexpected child")

    def forbidden(*args, **kwargs):
        pytest.fail("started a child without exclusive wait status")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    handler = signal.SIG_IGN if disposition == "ignored" else reap
    if disposition == "other-waiter":
        handler = signal.SIG_DFL
        monkeypatch.setattr(threading, "active_count", lambda: 2)
    previous = signal.signal(signal.SIGCHLD, handler)
    try:
        with pytest.raises(ChildProcessError):
            component._run_git(["sh", "-c", "exit 128"], cwd=tmp_path, env={}, timeout=1)
        assert signal.getsignal(signal.SIGCHLD) == handler
    finally:
        signal.signal(signal.SIGCHLD, previous)


@pytest.mark.parametrize("timeout", [False, True])
def test_lost_child_is_never_signalled_or_accepted(tmp_path, monkeypatch, waitid_support, timeout):
    read_git = component._read_git
    signals = []

    def stolen(child, *args):
        # Model another waiter consuming exactly our short-lived child's status.
        pid, status = os.waitpid(child.pid, 0)
        assert pid == child.pid and os.waitstatus_to_exitcode(status) == 128
        if timeout:
            raise subprocess.TimeoutExpired(child.args, 1)
        return read_git(child, *args)

    def record(pid, sig):
        signals.append((pid, sig))

    monkeypatch.setattr(component, "_read_git", stolen)
    monkeypatch.setattr(os, "killpg", record)
    monkeypatch.setattr(os, "kill", record)
    with pytest.raises(ChildProcessError):
        component._run_git(["sh", "-c", "exit 128"], cwd=tmp_path, env={}, timeout=1)
    assert not signals


@pytest.mark.parametrize("refused", [False, True])
def test_status_lost_at_reap_is_not_a_zero_exit(tmp_path, monkeypatch, refused):
    def reap_first(group, sig):
        # Simulate loss between the last observation and collection. No signal is sent.
        pid, status = os.waitpid(group, 0)
        assert pid == group and os.waitstatus_to_exitcode(status) == 128
        if refused:
            raise PermissionError("group signal refused")

    monkeypatch.setattr(os, "killpg", reap_first)
    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("signalled a released PID"))
    with pytest.raises(ChildProcessError):
        component._run_git(["sh", "-c", "exit 128"], cwd=tmp_path, env={}, timeout=2)


@pytest.mark.parametrize("mode", ["ignored", "denied", "cancel"])
def test_unconfirmed_cleanup_is_bounded_and_never_retried(
    tmp_path, monkeypatch, local_public_remote, mode,
):
    remote, _, _, values = local_public_remote
    run = component._run_git
    install_local_transport(monkeypatch, remote)
    monkeypatch.setenv("CLAW_AUDIT_START", str(time.monotonic()))
    popen = subprocess.Popen
    children, waits = [], []

    def launch(*args, **kwargs):
        child = popen(*args, **kwargs)
        children.append(child)
        wait = child.wait

        def observed_wait(timeout=None):
            waits.append(timeout)
            return wait(timeout=timeout)

        child.wait = observed_wait
        return child

    def sleepy_clone(command, **kwargs):
        assert "clone" in command
        return run(["sleep", "1.2"], cwd=kwargs["cwd"], env=kwargs["env"], timeout=0.08)

    def refuse(pid, sig):
        assert pid == children[-1].pid
        if mode == "ignored":
            return  # The signal is reported sent but the child never confirms exit.
        if mode == "cancel":
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        raise PermissionError("signal refused")

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(component, "_run_git", sleepy_clone)
    monkeypatch.setattr(os, "killpg", refuse)
    monkeypatch.setattr(os, "kill", refuse)
    start = time.monotonic()
    try:
        with pytest.raises((SystemExit, OSError, subprocess.SubprocessError)) as caught:
            component.clone_public(None, tmp_path / "failed", values)
        assert time.monotonic() - start < 1
        assert len(children) == 1 and None not in waits
        assert not isinstance(caught.value, subprocess.TimeoutExpired)
        if mode == "cancel":
            assert isinstance(caught.value, SystemExit) and caught.value.code == 143
        else:
            assert component.failure_stage(caught.value, "") == "public_clone"
        assert children[0].stdout.closed and children[0].stderr.closed
    finally:
        # Let only our own finite sleepers exit, outside the measured audit interval.
        for child in children:
            popen.wait(child, timeout=3)


def test_refused_group_signal_makes_timeout_nonretryable(tmp_path, monkeypatch, waitid_support):
    def refuse(group, sig):
        raise PermissionError("group signal refused")

    monkeypatch.setattr(os, "killpg", refuse)
    with pytest.raises(subprocess.SubprocessError) as caught:
        component._run_git(["sleep", "2"], cwd=tmp_path, env=_git_environment(), timeout=0.1)
    assert not isinstance(caught.value, subprocess.TimeoutExpired)


def test_missing_promised_objects_hold_even_when_source_is_reachable(
    tmp_path, monkeypatch, local_public_remote,
):
    remote, _, _, values = local_public_remote
    _, commands = install_local_transport(monkeypatch, remote, force_filtered=True)
    workspace = tmp_path / "unmaterialized"
    with pytest.raises(subprocess.CalledProcessError) as failure:
        component.clone_public(None, workspace, values)
    assert failure.value.returncode == 128
    assert b"lazy fetching disabled" in failure.value.stderr
    assert any("checkout" in command for command in commands)
    assert not (workspace / "publicmech/scripts/payload.py").exists()
