"""Public audit component and strict final receipt union.

Only protected code runs here. Candidate manifests are parsed as data; candidate
Python is never imported. Public reports are incomplete whenever private work is
owed. The required aggregate authenticates their Actions artifact before use.
"""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import GovernanceError
from . import automatic_private_audit as auto
from . import private_audit_coverage as coverage
from . import private_scaleup_audit as manual
from . import scaleup_transition as transition
from .artifacts.scripts.check_vendored_sync import _git_environment, parse_manifest
from .fleet_audit import _commit_at
from .public_repository_metadata import (
    REPOSITORY,
    PublicMetadataFailure,
    PublicRepositoryMetadata,
    diagnostic_suffix,
)

CLONE_BUDGET = 15 * 60  # Leave five minutes for verification and publication.
GIT_CLEANUP_TIMEOUT = 0.5
LANES = ("protected", "candidate")
ROW_FIELDS = {
    "key",
    "github",
    "head",
    "pin",
    "state",
    "expected_artifacts",
    "checked_artifacts",
    "issues",
}
STATES = {"audited", "tracked", "pending_bootstrap"}

DIAGNOSTIC_STAGES = frozenset({
    "arguments", "configuration", "protected_runtime", "parent_binding",
    "public_component", "manifest_binding", "coverage_obligation", "public_metadata",
    "public_clone", "public_materialization", "source_preparation", "protected_audit",
    "candidate_completeness", "receipt_validation", "parent_recheck", "receipt",
})


def failure_stage(error: Exception, fallback: str) -> str:
    value = getattr(error, "_public_fleet_stage", None)
    return value if isinstance(value, str) and value in DIAGNOSTIC_STAGES else fallback


@contextmanager
def diagnostic_stage(stage: str) -> Iterator[None]:
    """Annotate failures with a closed phase while preserving their original type."""
    if stage not in DIAGNOSTIC_STAGES:
        raise ValueError("unsupported public diagnostic stage")
    try:
        yield
    except Exception as error:
        # An inner phase is more precise than its enclosing audit phase.
        setattr(error, "_public_fleet_stage", failure_stage(error, stage))
        raise


def git(root: Path, *arguments: str) -> str:
    started = time.monotonic()
    timeout = 180.0
    if arguments[0] in {"clone", "sparse-checkout", "checkout"}:
        timeout = min(timeout, manual.transfer_remaining(CLONE_BUDGET))
        if timeout <= 0:
            raise subprocess.TimeoutExpired(["git"], 0)
    return _run_git(
        ["git", "-c", "core.hooksPath=/dev/null", *arguments],
        cwd=root, env=_git_environment(), timeout=timeout, deadline=started + timeout,
    )


def _require_exclusive_waiter() -> None:
    # This CLI is single-threaded. An ignored SIGCHLD discards exit status,
    # and a handler or another thread can reap Git between observation and killpg.
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL or threading.active_count() != 1:
        raise ChildProcessError("Git requires exclusive child handling")


def _git_exited(pid: int) -> bool:
    """Check that this is still our child without releasing its group ID."""
    flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
    waitid = getattr(os, "waitid", None)
    if waitid is not None:
        result = waitid(os.P_PID, pid, flags)
        if result is None:
            return False
        if result.si_pid != pid:
            raise ChildProcessError("unexpected Git child status")
        return True

    # Older macOS Python builds omit os.waitid. A process event alone cannot
    # prove parentage. Use the same non-reaping system call or fail closed.
    import ctypes

    if sys.platform not in {"darwin", "linux"}:
        raise ChildProcessError("cannot verify Git child ownership")
    # siginfo_t starts with int si_signo on both systems. Reserve aligned
    # storage for the entire structure and read only that first field.
    info = (ctypes.c_long * 64)()
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.waitid(os.P_PID, pid, info, flags) != 0:
        raise OSError(ctypes.get_errno(), "cannot observe Git child")
    signo = ctypes.c_int.from_buffer(info).value
    if signo not in (0, signal.SIGCHLD):
        raise ChildProcessError("unexpected Git child status")
    return signo == signal.SIGCHLD


def _read_git(
    process: subprocess.Popen[bytes], deadline: float, timeout: float, cancelled: Callable[[], bool],
) -> tuple[bytes, bytes]:
    """Drain both pipes without communicate(), which would also reap Git."""
    stdout, stderr = bytearray(), bytearray()
    with selectors.DefaultSelector() as pipes:
        assert process.stdout is not None and process.stderr is not None
        pipes.register(process.stdout, selectors.EVENT_READ, stdout)
        pipes.register(process.stderr, selectors.EVENT_READ, stderr)
        while True:
            if cancelled():
                raise SystemExit(128 + signal.SIGTERM)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(process.args, timeout, bytes(stdout), bytes(stderr))
            if not pipes.get_map():
                if _git_exited(process.pid):
                    return bytes(stdout), bytes(stderr)
                time.sleep(min(0.01, remaining))
                continue
            for key, _ in pipes.select(min(0.1, remaining)):
                chunk = os.read(key.fd, 65536)
                if chunk:
                    key.data.extend(chunk)
                else:
                    pipes.unregister(key.fd)


def _reap_git(process: subprocess.Popen[bytes]) -> int:
    """Bound collection and require a real status. Popen.wait treats ECHILD as zero."""
    deadline = time.monotonic() + GIT_CLEANUP_TIMEOUT
    while True:
        pid, status = os.waitpid(process.pid, os.WNOHANG)
        if pid == process.pid:
            process.returncode = os.waitstatus_to_exitcode(status)
            return process.returncode
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.SubprocessError("Git cleanup was not confirmed")
        time.sleep(min(0.01, remaining))


def _stop_git(process: subprocess.Popen[bytes], expired: subprocess.TimeoutExpired | None) -> int:
    _require_exclusive_waiter()
    if process.returncode is not None:
        raise ChildProcessError("Git was already reaped")
    exited = _git_exited(process.pid)
    group_stopped = True
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # macOS can refuse an empty group. A live leader still deserves a
        # bounded cleanup attempt, but killing it alone cannot authorize retry.
        group_stopped = False
        if not exited and not _git_exited(process.pid):
            try:
                os.kill(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    code = _reap_git(process)
    if expired is not None:
        if code and (exited or code != -signal.SIGKILL):
            raise subprocess.CalledProcessError(
                code, process.args, expired.output, expired.stderr
            )
        if not group_stopped:
            raise subprocess.SubprocessError("Git group cleanup was not confirmed")
        raise expired
    return code


def _run_git(
    command: list[str], *, cwd: Path, env: dict[str, str], timeout: float,
    deadline: float | None = None,
) -> str:
    """The single-threaded audit owns Git's entire session until cleanup."""
    if deadline is None:
        deadline = time.monotonic() + timeout
    if time.monotonic() >= deadline:
        raise subprocess.TimeoutExpired(command, timeout)
    cancelled = False

    def cancel(*_: object) -> None:
        nonlocal cancelled
        cancelled = True  # Defer cancellation while launching or reaping the group.

    _require_exclusive_waiter()
    previous = signal.signal(signal.SIGTERM, cancel)
    try:
        process = subprocess.Popen(
            command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True,
        )
        # Close both pipes on every path without Popen.__exit__'s unbounded wait.
        assert process.stdout is not None and process.stderr is not None
        with process.stdout, process.stderr:
            expired = None
            try:
                # Process creation can itself spend the entire remaining allowance.
                stdout, stderr = _read_git(process, deadline, timeout, lambda: cancelled)
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(command, timeout, stdout, stderr)
            except ChildProcessError:
                # Never address a numeric PID or group after losing the child.
                raise
            except subprocess.TimeoutExpired as error:
                expired = error
            except BaseException:
                _stop_git(process, None)
                raise
            code = _stop_git(process, expired)
    finally:
        signal.signal(signal.SIGTERM, previous)
        if cancelled:
            raise SystemExit(128 + signal.SIGTERM)
    if code:
        raise subprocess.CalledProcessError(code, command, stdout, stderr)
    return stdout.decode().strip()


def manifests(public, binding: dict):
    values = {}
    hashes = {}
    for lane, ref in (
        ("protected", binding["protected_main_sha"]),
        ("candidate", binding["checkout_sha"]),
    ):
        raw = auto.public_blob(public, auto.MANIFEST_PATH, ref)
        values[lane], hashes[lane] = parse_manifest(raw), manual.digest(raw)
    return values, hashes


def prepare_sources(root: Path) -> None:
    from .infrastructure_admission import trusted_source_ref

    refs = set()
    selected = trusted_source_ref(root)
    if selected:
        refs.add(selected)
    # An optional protected extension owns later public consumer declarations.
    # Absence is not interpreted as an admission for a candidate-only consumer.
    if (root / "src/kg_microbe_governance/consumer_admission.py").is_file():
        from .consumer_admission import source_refs  # type: ignore[import-not-found]

        refs.update(source_refs(root))
    for ref in sorted(refs):
        auto.check(manual.is_sha(ref))
        git(
            root,
            "fetch",
            "--no-tags",
            "--no-prune",
            "--no-write-fetch-head",
            "origin",
            ref,
        )


def bootstrap_refs(root: Path) -> dict[str, str]:
    from .infrastructure_admission import ADMITTED, validate_packaged_transition

    result = {}
    path = (
        root
        / "src/kg_microbe_governance/releases/edgemech-infrastructure-admission-v1.json"
    )
    if path.exists():
        result[ADMITTED.key] = validate_packaged_transition(root)["bootstrap_main_ref"]
    if (root / "src/kg_microbe_governance/consumer_admission.py").is_file():
        from .consumer_admission import SPECS, parse_policy  # type: ignore[import-not-found]

        for spec in SPECS:
            path = root / spec.declaration
            if spec.consumer.key != "scaleupmech" and path.is_file():
                result[spec.consumer.key] = parse_policy(path.read_bytes(), spec)[
                    "bootstrap_main_ref"
                ]
    return result


def candidate_bootstrap_refs(trusted: Path, binding: dict, manifest) -> dict[str, str]:
    """Proposed completeness only; these data never activate deployed admission."""
    module = trusted / "src/kg_microbe_governance/consumer_admission.py"
    if not module.is_file():
        raise GovernanceError(
            "Prospective public bootstrap requires protected consumer_admission framework (PR1056)"
        )
    from .consumer_admission import compose  # type: ignore[import-not-found]
    from .fleet_audit import _head_blob

    ref = binding["checkout_sha"]
    auto.check(manual.is_sha(ref))
    git(
        trusted,
        "fetch",
        "--no-tags",
        "--no-prune",
        "--no-write-fetch-head",
        "origin",
        ref,
    )

    def read(path: str) -> bytes:
        auto.check(
            path in {auto.MANIFEST_PATH, "src/kg_microbe_fleet/fleet.yaml"}
            or (
                path.startswith("src/kg_microbe_governance/releases/")
                and path.endswith(".json")
                and ".." not in path
            )
        )
        blob = _head_blob(trusted, ref, path)
        if blob is None:
            raise FileNotFoundError(path)
        auto.check(blob[0] == "100644")
        return blob[1]

    _, composed, additions = compose(
        read, read("src/kg_microbe_fleet/fleet.yaml"), read(auto.MANIFEST_PATH)
    )
    auto.check(composed.consumers == manifest.consumers)
    result = {}
    for key, admission in additions.items():
        if key == "scaleupmech":
            continue
        source_ref = admission.policy["source_ref"]
        git(
            trusted,
            "fetch",
            "--no-tags",
            "--no-prune",
            "--no-write-fetch-head",
            "origin",
            source_ref,
        )
        source_blob = _head_blob(trusted, source_ref, auto.MANIFEST_PATH)
        auto.check(
            source_blob == ("100644", admission.source_content), "source_unverified"
        )
        result[key] = admission.policy["bootstrap_main_ref"]
    return result


def pending_by_lane(trusted: Path, binding: dict, values: dict, rows: dict) -> dict:
    protected = bootstrap_refs(trusted)
    candidate = dict(protected)
    proposed = any(
        row.get("state") == "pending_bootstrap" and row.get("key") not in protected
        for row in rows.get("candidate", [])
    )
    if proposed:
        candidate.update(
            candidate_bootstrap_refs(trusted, binding, values["candidate"])
        )
    return {"protected": protected, "candidate": candidate}


def clone_public(public, workspace: Path, values: dict) -> dict[str, Path]:
    consumers: dict[str, Any] = {}
    reviewed = transition.public_lane(values)
    for manifest in values.values():
        deferred = transition.private_keys(manifest)
        for key, consumer in manifest.consumers.items():
            if key in deferred:
                coverage.obligation(manifest)  # exact policy or refusal, never clone
                continue
            auto.check(
                key not in consumers or consumers[key] == consumer, "source_unverified"
            )
            consumers[key] = consumer
    names = {consumer.github for consumer in consumers.values()}
    metadata_client = (
        PublicRepositoryMetadata(names) if reviewed is None
        else PublicRepositoryMetadata(names, reviewed_manifest=reviewed)
    )
    roots = {}
    workspace.mkdir(parents=True, exist_ok=False)
    for key, consumer in sorted(consumers.items()):
        with diagnostic_stage("public_metadata"):
            with manual.transfer_window(manual.transfer_remaining(CLONE_BUDGET)):
                metadata = metadata_client.get(consumer.github)
            auto.check(
                metadata.get("full_name") == consumer.github
                and metadata.get("private") is False
                and metadata.get("visibility", "public") == "public"
                and (key != transition.KEY or (
                    metadata.get("id") == manual.PRIVATE_ID and metadata.get("visibility") == "public"
                ))
                and metadata.get("default_branch") == "main",
                "source_unverified",
            )
        target = workspace / key
        # Lazy fetching stays disabled for every Git command. Fetch the current
        # tree's blobs up front; depth one avoids history and sparse checkout
        # still limits materialized files. A blobless clone cannot do this checkout.
        with diagnostic_stage("public_clone"):
            for attempt in (1, 2):
                started = time.monotonic()
                try:
                    git(
                        workspace, "clone", "--no-checkout", "--depth", "1", "--branch", "main",
                        f"https://github.com/{consumer.github}.git", str(target),
                    )
                    break
                except subprocess.TimeoutExpired:
                    # Use only the verified public name. Never echo Git arguments or output.
                    name = consumer.github
                    identity = ""
                    if (len(name) <= 200 and REPOSITORY.fullmatch(name)
                            and name.casefold() != manual.PRIVATE.casefold()):
                        identity = f" repository={name}"
                    print(
                        f"public_clone_timeout{identity} attempt={attempt} "
                        f"elapsed_ms={int((time.monotonic() - started) * 1000)}",
                        file=sys.stderr,
                    )
                    if (attempt == 2 or "CLAW_AUDIT_START" not in os.environ
                            or manual.transfer_remaining(CLONE_BUDGET) <= 0):
                        raise
                    target = Path(tempfile.mkdtemp(prefix=".retry-", dir=workspace))
        targets = set()
        for manifest in values.values():
            if key in manifest.consumers:
                targets.add(manifest.pin_path)
                targets.update(
                    a.target.replace("{package_path}", consumer.package_path)
                    for a in manifest.artifacts_for(consumer)
                )
        with diagnostic_stage("public_materialization"):
            git(target, "sparse-checkout", "init", "--no-cone")
            git(target, "sparse-checkout", "set", "--no-cone", *sorted(targets))
            git(target, "checkout", "--detach", "origin/main")
            if key == transition.KEY:
                transition.verify_installation(target, _commit_at(target, "origin/main"), reviewed)
        roots[key] = target
    return roots


def public_component(public, trusted: Path, binding: dict, workspace: Path) -> dict:
    with diagnostic_stage("manifest_binding"):
        values, hashes = manifests(public, binding)
        protected = values["protected"]
        auto.check(
            (trusted / auto.MANIFEST_PATH).read_bytes()
            == auto.public_blob(public, auto.MANIFEST_PATH, binding["protected_main_sha"])
        )
    with diagnostic_stage("coverage_obligation"):
        obligation = auto.private_obligation(public, binding, manual.load_policy())
    with diagnostic_stage("public_materialization"):
        roots = clone_public(public, workspace, values)
    with diagnostic_stage("source_preparation"):
        prepare_sources(trusted)
    with diagnostic_stage("protected_audit"):
        item = coverage.obligation(protected)
        deferred = {} if item is None else {item.key: item}
        protected_roots = {
            key: roots[key] for key in protected.consumers if key not in deferred
        }
        if (
            trusted / "src/kg_microbe_governance/releases/mech-cycle-v2-canary.json"
        ).exists():
            from .cycle_release_audit import audit_release

            result = audit_release(trusted, protected_roots, private_obligations=deferred)
            auto.check(result.get("public_component_ok") is True)
            raw_rows = [row for row in result["repositories"] if row["key"] not in deferred]
        else:
            from .fleet_audit import audit_fleet_pins

            pins = {
                git(root, "show", f"HEAD:{protected.pin_path}")
                for root in protected_roots.values()
            }
            auto.check(len(pins) == 1)
            ref = next(iter(pins))
            auto.check(manual.is_sha(ref))
            git(trusted, "merge-base", "--is-ancestor", ref, "HEAD")
            fleet_result = audit_fleet_pins(
                protected_roots, ref, private_obligations=deferred
            )
            auto.check(
                all(
                    issue.code == "private_verification_required"
                    for issue in fleet_result.issues
                )
            )
            raw_rows = [asdict(row) for row in fleet_result.repositories]
        pending = bootstrap_refs(trusted)
    prospective = None
    rows: dict[str, list[dict[str, Any]]] = {"protected": [], "candidate": []}
    for row in raw_rows:
        count = len(protected.artifacts_for(protected.consumers[row["key"]]))
        is_pending = row.get("state") == "pending_infrastructure_bootstrap"
        rows["protected"].append(
            {
                "key": row["key"],
                "github": row["github"],
                "head": row["head"],
                "pin": row["pin"],
                "state": "pending_bootstrap" if is_pending else "audited",
                "expected_artifacts": count,
                "checked_artifacts": 0 if is_pending else row["checked_artifacts"],
                "issues": row["issues"],
            }
        )
    with diagnostic_stage("candidate_completeness"):
        candidate_private = transition.private_keys(values["candidate"])
        for key, consumer in values["candidate"].consumers.items():
            if key in candidate_private:
                continue
            root = roots[key]
            head = _commit_at(root, "origin/main")
            artifacts = values["candidate"].artifacts_for(consumer)
            missing = []
            for artifact in artifacts:
                path = artifact.target.replace("{package_path}", consumer.package_path)
                if (
                    git(
                        root, "ls-tree", "--format=%(objecttype)", "origin/main", "--", path
                    )
                    != "blob"
                ):
                    missing.append(path)
            if missing and key not in pending:
                if prospective is None:
                    prospective = candidate_bootstrap_refs(
                        trusted, binding, values["candidate"]
                    )
                candidate_pending = {**pending, **prospective}
            else:
                candidate_pending = pending
            is_pending = bool(
                missing
                and candidate_pending.get(key) == head
                and len(missing) == len(artifacts)
            )
            if is_pending:
                if key in protected.consumers:
                    auto.check(
                        values["candidate"].artifacts_for(consumer)
                        == protected.artifacts_for(protected.consumers[key])
                    )
            auto.check(not missing or is_pending, "inspection_invalid")
            rows["candidate"].append(
                {
                    "key": key,
                    "github": consumer.github,
                    "head": head,
                    "pin": None,
                    "state": "pending_bootstrap" if is_pending else "tracked",
                    "expected_artifacts": len(artifacts),
                    "checked_artifacts": 0 if is_pending else len(artifacts),
                    "issues": [],
                }
            )
    report = {
        "version": 1,
        "kind": "public_fleet_component",
        "parent": binding,
        "manifest_sha256": hashes,
        "public_component_ok": True,
        "full_fleet_ok": not obligation["required"],
        "private_required": obligation["required"],
        "lanes": rows,
    }
    with diagnostic_stage("receipt_validation"):
        validate_report(
            auto.canonical(report),
            values,
            hashes,
            binding,
            {"protected": pending, "candidate": {**pending, **(prospective or {})}},
        )
    with diagnostic_stage("parent_recheck"):
        auto.check(
            auto.parent_binding(
                public,
                binding["run_id"],
                binding["run_attempt"],
                checkout_sha=binding["checkout_sha"],
            )
            == binding
        )
    return report


def validate_report(
    raw: bytes, values: dict, hashes: dict, binding: dict, pending: dict
) -> dict:
    value = manual.parse_json(raw)
    auto.check(
        isinstance(value, dict)
        and set(value)
        == {
            "version",
            "kind",
            "parent",
            "manifest_sha256",
            "public_component_ok",
            "full_fleet_ok",
            "private_required",
            "lanes",
        }
    )
    transition.public_lane(values)
    private = any(transition.private_keys(manifest) for manifest in values.values())
    parent = value["parent"]
    auto.check(
        type(value["version"]) is int
        and value["version"] == 1
        and value["kind"] == "public_fleet_component"
        and isinstance(parent, dict)
        # Dict equality alone treats True and 1.0 as the integer 1.
        and all(
            manual.positive(parent.get(field))
            for field, identifier in binding.items()
            if type(identifier) is int
        )
        and parent == binding
        and value["manifest_sha256"] == hashes
        and value["public_component_ok"] is True
        and value["private_required"] is private
        and value["full_fleet_ok"] is (not private)
        and isinstance(value["lanes"], dict)
        and set(value["lanes"]) == set(LANES)
    )
    heads: dict[str, str] = {}
    for lane in LANES:
        manifest = values[lane]
        rows = value["lanes"][lane]
        expected = set(manifest.consumers) - transition.private_keys(manifest)
        auto.check(isinstance(rows, list) and len(rows) == len(expected))
        keys = []
        for row in rows:
            auto.check(
                isinstance(row, dict)
                and set(row) == ROW_FIELDS
                and row.get("key") in expected
            )
            key = row["key"]
            keys.append(key)
            if key == transition.KEY:
                auto.check(transition.complete_public_row(manifest, row))
            consumer = manifest.consumers[key]
            count = len(manifest.artifacts_for(consumer))
            auto.check(
                row["github"] == consumer.github
                and manual.is_sha(row["head"])
                and row["issues"] == []
                and row["state"] in STATES
                and type(row["expected_artifacts"]) is int
                and row["expected_artifacts"] == count
                and type(row["checked_artifacts"]) is int
            )
            # Both lanes use the same checkout for each shared consumer.
            auto.check(key not in heads or heads[key] == row["head"])
            heads[key] = row["head"]
            if row["state"] == "pending_bootstrap":
                auto.check(
                    pending.get(lane, {}).get(key) == row["head"]
                    and row["pin"] is None
                    and row["checked_artifacts"] == 0
                )
            else:
                auto.check(
                    row["checked_artifacts"] == count
                    and row["state"]
                    == ("audited" if lane == "protected" else "tracked")
                )
                auto.check(
                    manual.is_sha(row["pin"])
                    if lane == "protected"
                    else row["pin"] is None
                )
        auto.check(len(keys) == len(set(keys)) and set(keys) == expected)
    return value


def authenticate_report(public, trusted: Path, binding: dict) -> dict:
    values, hashes = manifests(public, binding)
    raw, artifact = auto.artifact_bytes(
        public,
        binding["run_id"],
        f'public-fleet-{binding["run_id"]}-{binding["run_attempt"]}',
    )
    run = public.get(
        f'/repos/{manual.CONTROL}/actions/runs/{binding["run_id"]}/attempts/{binding["run_attempt"]}'
    )
    auto.check(manual.utc(artifact["created_at"]) >= manual.utc(run["run_started_at"]))
    candidate_report = manual.parse_json(raw)
    auto.check(
        isinstance(candidate_report, dict)
        and isinstance(candidate_report.get("lanes"), dict)
    )
    return validate_report(
        raw,
        values,
        hashes,
        binding,
        pending_by_lane(trusted, binding, values, candidate_report["lanes"]),
    )


def finalize(public, trusted: Path, binding: dict, evidence, *, report: dict) -> None:
    # Reparse the closed report against current immutable inputs even for callers
    # that obtained it earlier. Raw private JSON is never accepted here.
    values, hashes = manifests(public, binding)
    validate_report(
        auto.canonical(report),
        values,
        hashes,
        binding,
        pending_by_lane(trusted, binding, values, report["lanes"]),
    )
    for lane in LANES:
        manifest = values[lane]
        required = bool(transition.private_keys(manifest))
        private = {"scaleupmech": evidence} if required else {}
        auto.check(not required or isinstance(evidence, auto.VerifiedPrivateEvidence))
        coverage.complete_rows(
            manifest.consumers,
            report["lanes"][lane],
            private,
            manifest,
            now=datetime.now(timezone.utc),
        )


def failure_code(error: Exception) -> str:
    """Return only closed public diagnostics, never exception text or subprocess output."""
    if isinstance(error, manual.AuditError):
        return error.code if isinstance(error.code, str) and error.code in manual.CODES else "unexpected_failure"
    if isinstance(error, subprocess.TimeoutExpired):
        return "subprocess_timeout"
    if isinstance(error, subprocess.SubprocessError):
        return "subprocess_failed"
    if isinstance(error, GovernanceError):
        return "governance_invalid"
    if isinstance(error, OSError):
        return "filesystem_error"
    if isinstance(error, ValueError):
        return "invalid_value"
    return "unexpected_failure"


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trusted-root", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkout-sha", required=True)
    args = parser.parse_args(argv)
    stage = "arguments"
    try:
        from .automatic_private_audit_cli import (
            append_receipt,
            integer,
            protected_runtime,
        )

        auto.check(
            not args.output.exists() and manual.is_sha(args.checkout_sha),
            "invalid_arguments",
        )
        stage = "configuration"
        run_id, run_attempt = integer("GITHUB_RUN_ID"), integer("GITHUB_RUN_ATTEMPT")
        public = manual.GitHubRead(os.environ.get("GH_PUBLIC_READ_TOKEN", ""))
        stage = "protected_runtime"
        trusted_sha = protected_runtime(public, args.trusted_root)
        stage = "parent_binding"
        binding = auto.parent_binding(
            public,
            run_id,
            run_attempt,
            checkout_sha=args.checkout_sha,
        )
        auto.check(binding["protected_main_sha"] == trusted_sha)
        stage = "public_component"
        report = public_component(public, args.trusted_root, binding, args.workspace)
        stage = "receipt"
        append_receipt(args.output, report)
        print("public_fleet_component_complete_private_obligations_explicit")
        return 0
    except Exception as error:
        stage = failure_stage(error, stage)
        metadata_diagnostic = diagnostic_suffix(error) if stage == "public_metadata" else ""
        print(
            f"public_fleet_component_failed stage={stage} code={failure_code(error)}{metadata_diagnostic}",
            file=sys.stderr,
        )
        # The first job may request one fresh runner. Never classify stderr,
        # a generic exit code or a failure in another phase as quota exhaustion.
        if (
            stage == "public_metadata"
            and type(error) is PublicMetadataFailure
            and metadata_diagnostic
            and error.quota_exhausted
            and os.environ.get("GITHUB_JOB") == "public-first"
            and (output := os.environ.get("GITHUB_OUTPUT"))
        ):
            try:
                with Path(output).open("a", encoding="utf-8") as stream:
                    stream.write("reason=anonymous_quota_exhausted\n")
            except OSError:
                # A close can fail even after the marker reached the file.
                print("public_fleet_quota_handoff_failed code=filesystem_error", file=sys.stderr)
                return 1
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
