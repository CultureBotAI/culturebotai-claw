"""Read-only export of supervisor goal-cycle state (``cycle-status-export``, schema_version 1).

``kg-microbe-workflows cycle-status-export --runtime PATH [--runtime PATH ...]`` reads
one or more explicit supervisor runtimes and prints one deterministic JSON
document describing, per supervised repository, where its goal cycle stands.

Inputs, and nothing else: ``<runtime>/config.json``, ``heartbeat.json``, ``STOP``
(existence only), ``<key>/ledger.json``, ``<key>/status.json``,
``<key>/cycles/cycle-NNNNNN/{issue,pr}-scope.json``, the fleet manifest and the
file a runtime config pins as ``manifest_path`` (read only to compare its SHA-256
with the loaded manifest's bytes). The export never writes into a runtime,
never creates a ledger, and makes no network, ``gh``, ``git`` or subprocess call. ``completion.json`` is never read:
an unverified receipt is not authority. Only verified closure records count.

Privacy: rows carry counts, closed enums, digests and timestamps. Native
identities, action messages, ``blocked_reason`` text, agent progress text,
issue/PR titles, branch names, profile/source paths and ``run_id`` (only its
opaque ``run_key``) are never emitted. Applicability reasons are reduced to
``reason_recorded``.

Scope: ``--public`` and ``--repository-key`` select rows, and a run (with its
run-level warnings) is emitted only when at least one of its targets is
selected. Claw is never a public row. A requested ``--repository-key`` that
``--public`` excludes is an input error; one that no given runtime supervises is
the warning ``requested_key_unsupervised`` beside the rows that exist, and an
export that selects no row at all warns ``no_rows_selected``.

Legacy (``schema_version`` 1) ledgers record no stage keys. Their stage keys
for stages 1-4 and the mandatory flag of stage 4 are inferred from the 1.0.0
parent sequence, the same fallback the supervisor's ``record_stage_key`` and
``kg_microbe_progress._stage_keys`` use; applicability is ``unknown``.

Exit codes: 0 every row ok, current and not held with no warnings; 1 usage or
input error, or an untrustworthy runtime identity (nothing on stdout); 2 the
export was emitted but a row is ``not_initialized`` or ``state_invalid``, or a
frozen scope or verified budget is invalid; 3 the export is complete but has
warnings (stale, held, unverifiable local cleanup, durability alert or
unverified durability, supervisor heartbeat, an unsupervised requested key, no
row selected). Every enum below is a closed set mirrored in
``schema/cycle-status-export.yaml``.
"""
from __future__ import annotations

import argparse
import copy
import functools
import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any, NoReturn

from jsonschema.validators import validator_for
from linkml.generators.jsonschemagen import JsonSchemaGenerator
from linkml_runtime.linkml_model.meta import SchemaDefinition

from kg_microbe_fleet import FleetManifest, load_fleet_manifest
from kg_microbe_workflows import (
    CLOSURE_STEPS,
    LEGACY_CLOSURE_STEPS,
    LEGACY_STAGE_KEYS,
    MAINTENANCE_PARENT_VERSION,
    PARENT_PATH,
    REQUIRED_OUTPUTS,
    WorkflowError,
    evidence_stage_key,
    load_document,
    portable_effective_digest,
    stage_keys_for_version,
)
from kg_microbe_workflows.issue_triage import live_deferred_budget, validate_frozen_issue_scope
from kg_microbe_workflows.pr_maintenance import PR_MAINTENANCE_POLICY
from kg_microbe_workflows.pr_maintenance_remote import validate_frozen_pr_scope
from kg_microbe_workflows.session_durability import public_summary

from . import (
    MAX_INPUT_BYTES,
    PHASES,
    ProgressError,
    _blocker,
    _cycle_version,
    atomic_write_json,
    digest,
    read_json,
    run_key,
)

SCHEMA_VERSION = 1
EXPORT_NAME = "cycle-status-export"
SCHEMA_PATH = Path(__file__).parent / "schema/cycle-status-export.yaml"
DISTRIBUTION = "kg-microbe-orchestration"
DEFAULT_MAX_AGE_SECONDS = 900
FUTURE_TOLERANCE_SECONDS = 60
CLAW_KEY = "claw"
CLAW_GITHUB = "CultureBotAI/culturebotai-claw"
# Hash runtime pins in bounded chunks (#1326). The loader supplies the digest
# of the bytes it parsed, even if the source path has since been replaced.
MAX_MANIFEST_BYTES = MAX_INPUT_BYTES
HASH_CHUNK_BYTES = 1 << 16
# Parent versions with a packaged template. Anything else fails closed per row.
KNOWN_PARENT_VERSIONS = ("1.0.0", "2.0.0", MAINTENANCE_PARENT_VERSION)
# A schema_version 1 ledger predates pinned workflows: four goals, then stage 5
# means "requires reviewed migration" (supervisor decide/last_stage).
LEGACY_LEDGER_STAGE_COUNT = 4

ROW_STATES = ("ok", "not_initialized", "state_invalid")
ERROR_CODES = (
    "ledger_absent", "unreadable_ledger", "unreadable_status", "identity_mismatch",
    "unsupported_ledger_schema", "malformed_ledger", "workflow_pin_mismatch",
    "unsupported_parent_version", "cycle_version_conflict", "invalid_cycle",
    "stage_out_of_range", "stage_key_mismatch", "mandatory_stage_not_enabled",
    "closure_policy_mismatch", "invalid_observation", "future_observation",
)
HEARTBEAT_OBSERVATIONS = ("current", "stale", "missing", "future")
BLOCKER_CODES = (
    "none", "closure_repairs_exhausted", "agent_busy", "composer_unavailable",
    "working_tree_changes", "goal_cancelled", "goal_identity_changed", "review_required",
    "repository_freshness_hold",
)
TICK_BLOCKERS = ("repository_freshness_hold", "unknown")
HELD_PHASES = ("blocked", "requires_intervention", "closure_blocked", "requires_migration", "unavailable")
HOLD_REASONS = (
    "held_phase", "latest_tick_held_phase", "repository_freshness_hold", "stop_requested",
    "policy_notification_required", "legacy_migration_required",
)
APPLICABILITY = ("enabled", "blocked", "not_applicable", "unknown")
PR_LIMIT_SOURCES = (
    "not_applicable_parent_version", "default", "manifest", "archived_stage1_scope",
    "invalid_frozen_scope",
)
INVENTORY_STATES = (
    "frozen", "invalid", "absent", "pending_freshness", "not_applicable_parent_version",
    "not_required_parent_2_0",
)
BUDGET_STATES = (
    "not_applicable_parent_version", "not_started", "unobservable", "active", "unused", "consumed",
    "no_verified_closure", "invalid",
)
OBLIGATION_STATUSES = ("verified", "pending", "unknown", "not_required")
OBLIGATION_REASONS = (
    "host_unobserved", "not_observed", "not_collected", "durability_alert",
    "durability_unknown", "durability_invalid", "no_change_closure", "parent_version",
)
REMOTE_STEPS = (
    "commit_and_push_pr", "independent_adversarial_review", "make_issues", "address_issues",
    "independent_rereview", "verify_checks", "merge", "delete_branch.remote",
)
LOCAL_STEPS = ("delete_branch.local", "delete_worktree", "checkout_ready", "session_durability")
WARNING_CODES = (
    "row_not_initialized", "row_state_invalid", "frozen_scope_invalid", "verified_budget_invalid",
    "stale_observation", "held", "durability_alert", "durability_unverified",
    "local_cleanup_unverifiable", "supervisor_heartbeat_missing", "supervisor_heartbeat_stale",
    "supervisor_heartbeat_future",
    # Not run-scoped: the first carries the requested repository key, the second nothing.
    "requested_key_unsupervised", "no_rows_selected",
)
# Warnings that make the export a partial failure (exit 2) rather than exit 3.
PARTIAL_FAILURE_WARNINGS = frozenset({
    "row_not_initialized", "row_state_invalid", "frozen_scope_invalid", "verified_budget_invalid",
})
# Steps a no-change closure does not perform. The supervisor's validate_receipt
# still requires a complete review with no remaining findings at the final head
# and checkout readiness for a no_changes receipt, so independent_adversarial_review
# and checkout_ready stay required. It forbids issues (so nothing to make, address
# or re-review), a PR and branch cleanup, skips worktree cleanup, and never queries
# required CI checks (verify_checks is the PR's required-check gate in
# verify_pr_member); it verifies "no open PR" and the unchanged HEAD instead.
NO_CHANGE_EXEMPT_STEPS = frozenset({
    "commit_and_push_pr", "make_issues", "address_issues", "independent_rereview",
    "verify_checks", "merge", "delete_branch.remote", "delete_branch.local", "delete_worktree",
})
ROW_KEYS = frozenset({
    "repository_key", "run_key", "state", "error_code", "cycle", "parent_version", "stage",
    "stage_key", "stage_count", "mandatory_stage", "applicability", "stage_plan", "status",
    "pinning", "effective_profile_hash", "workflow_sha256", "open_pr_limit",
    "stage1_inventory_status", "stage1_budget_state", "closure_obligations", "revision",
    "observed_at",
})
_GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")


class ExportInputError(ProgressError):
    """Usage or runtime-identity input the export cannot trust (exit 1)."""


class _RowInvalid(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Run:
    """One validated supervisor runtime: identity, targets and heartbeat observation."""

    def __init__(self, root: Path, run_id: str, targets: list[dict[str, Any]],
                 heartbeat_at: str | None, running: bool | None, stop_requested: bool,
                 observation: str, manifest_pin: str | None = None,
                 loaded_manifest_sha256: str | None = None) -> None:
        self.root, self.run_id, self.key = root, run_id, run_key(run_id)
        self.targets, self.heartbeat_at, self.running = targets, heartbeat_at, running
        self.stop_requested, self.observation = stop_requested, observation
        self.manifest_pin = manifest_pin  # SHA-256 of the config's manifest_path file
        self.loaded_manifest_sha256 = loaded_manifest_sha256  # bytes parsed by the supervisor
        self.warnings: set[str] = set()

    def host_unobserved(self) -> bool:
        """Local cleanup cannot be trusted from a host whose supervisor is not observed."""
        return self.observation != "current" or (self.stop_requested and self.running is False)


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("timestamp requires a timezone")
    try:
        # Every caller later emits the value in UTC; a parseable time whose UTC
        # form is out of range must fail here, where each caller maps ValueError.
        result.astimezone(timezone.utc)
    except OverflowError as error:
        raise ValueError("timestamp is outside the representable UTC range") from error
    return result


def _utc(value: Any) -> str:
    """Emit a validated timestamp in one canonical form (UTC, ISO 8601 with offset)."""
    return _parse_time(value).astimezone(timezone.utc).isoformat()


def _sha40(value: Any) -> str | None:
    return value if isinstance(value, str) and _GIT_SHA.fullmatch(value) else None


def _exists(path: Path) -> bool:
    """True when the entry exists; any other failure to look (EACCES, ELOOP) raises OSError."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _file_sha256(path: Path) -> str:
    """SHA-256 of a regular file's bytes, read in HASH_CHUNK_BYTES chunks.

    A FIFO, device or directory, or a file of more than MAX_MANIFEST_BYTES in
    total (by fstat, or while it is read), raises OSError (#1326). The
    descriptor is checked before anything else owns it and is closed on every
    path, including a directory that a file object would refuse (#1334).
    """
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        if info.st_size > MAX_MANIFEST_BYTES:
            raise OSError("file exceeds the manifest size limit")
        hasher = hashlib.sha256()
        total = 0
        while chunk := os.read(descriptor, HASH_CHUNK_BYTES):
            total += len(chunk)
            if total > MAX_MANIFEST_BYTES:  # the file grew after fstat
                raise OSError("file exceeds the manifest size limit")
            hasher.update(chunk)
        return hasher.hexdigest()
    finally:
        os.close(descriptor)


def canonical_bytes(document: dict[str, Any]) -> bytes:
    """The emitted bytes; identical to what ``atomic_write_json`` writes."""
    return (json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def _strip_observed_at(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _strip_observed_at(item) for key, item in value.items() if key != "observed_at"}
    if isinstance(value, list):
        return [_strip_observed_at(item) for item in value]
    return value


def state_revision(rows: list[dict[str, Any]]) -> str:
    """SHA-256 of the canonical rows with every ``observed_at`` key removed, at any depth."""
    canonical = json.dumps(_strip_observed_at(rows), sort_keys=True, separators=(",", ":"),
                           allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _json_schema() -> dict[str, Any]:
    schema = load_document(SCHEMA_PATH.read_text())
    if schema.get("imports") or "CycleStatusExport" not in schema.get("classes", {}):
        raise ProgressError("invalid cycle-status-export schema")
    return json.loads(JsonSchemaGenerator(
        SchemaDefinition(**schema), top_class="CycleStatusExport",
        not_closed=False, include_null=True,
    ).serialize())


json_schema = functools.lru_cache(maxsize=1)(_json_schema)


def validate_document(document: dict[str, Any]) -> None:
    """Closed LinkML shape plus the uniform row key set the schema cannot express."""
    schema = json_schema()
    errors = sorted(validator_for(schema)(schema).iter_errors(document), key=lambda e: str(e.path))
    if errors:
        raise ProgressError(f"invalid cycle-status export at {list(errors[0].path)}: {errors[0].message}")
    for row in document["repositories"]:
        if set(row) != ROW_KEYS:
            raise ProgressError("cycle-status row does not carry the uniform key set")
    if document["state_revision"] != state_revision(document["repositories"]):
        raise ProgressError("state_revision differs from its rows")


def _package_version() -> str:
    try:
        return metadata.version(DISTRIBUTION)
    except metadata.PackageNotFoundError:
        return "unknown"


def _row_skeleton(key: str, run: str, state: str, error: str | None) -> dict[str, Any]:
    row: dict[str, Any] = {name: None for name in ROW_KEYS}
    row.update(repository_key=key, run_key=run, state=state, error_code=error)
    return row


def _load_run(runtime: Path, manifest: FleetManifest, now: datetime, max_age: int) -> _Run:
    root = Path(runtime).absolute()
    if ".." in root.parts:
        # resolve() drops the component, so the alias comparison below could
        # never match and would blame a symlink that need not exist (#1330).
        raise ExportInputError("runtime must be named without '..' components; pass its canonical path")
    try:
        resolved = root.resolve()
    except (OSError, RuntimeError) as error:  # RuntimeError: a symlink loop on Python < 3.13
        raise ExportInputError("runtime must be an existing directory without symlink aliases") from error
    if resolved != root or not root.is_dir():
        raise ExportInputError("runtime must be an existing directory without symlink aliases")
    try:
        config = read_json(root / "config.json")
    except ProgressError as error:
        raise ExportInputError(str(error)) from error
    run_id = config.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ExportInputError("runtime config has no run identity")
    targets = config.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ExportInputError("runtime config has no targets")
    seen: set[str] = set()
    for target in targets:
        if not isinstance(target, dict) or not isinstance(target.get("repository_key"), str):
            raise ExportInputError("runtime target is malformed")
        key = target["repository_key"]
        if key in seen:
            raise ExportInputError("runtime target is duplicated")
        seen.add(key)
        # Messages never echo the config-derived key: the runtime may be one a
        # --public or --repository-key projection hides.
        if key == CLAW_KEY:
            expected = CLAW_GITHUB
        elif key in manifest.mechs:
            expected = manifest.mechs[key].github
        else:
            raise ExportInputError("runtime target is unknown to the fleet manifest")
        if target.get("github_repository") != expected:
            raise ExportInputError("runtime target GitHub identity differs from the manifest")
    pin = config.get("manifest_path")
    manifest_pin: str | None = None
    if pin:
        # The supervisor loads this file instead of the packaged manifest. Only its
        # bytes are compared; a relative pin depends on the supervisor's working
        # directory, so it cannot be verified here. Messages never echo the pin.
        try:
            if isinstance(pin, str):
                # load_fleet_manifest expands a leading "~" before it reads the
                # pin; an unknown "~user" raises RuntimeError (#1325). "~" is this
                # process's HOME, so the export must run with the supervisor's.
                pin = str(Path(pin).expanduser())
            if not isinstance(pin, str) or not Path(pin).is_absolute():
                raise ValueError("manifest pin is not an absolute path")
            manifest_pin = _file_sha256(Path(pin))
        except (OSError, ValueError, RuntimeError) as error:
            raise ExportInputError("a runtime config pins a fleet manifest that cannot be read") from error
    heartbeat_at: str | None = None
    loaded_manifest_sha256: str | None = None
    running: bool | None = None
    observation = "missing"
    if _exists(root / "heartbeat.json"):
        try:
            heartbeat = read_json(root / "heartbeat.json")
            stamp = _parse_time(heartbeat.get("updated_at"))
        except (ProgressError, ValueError) as error:
            raise ExportInputError("runtime heartbeat is unreadable") from error
        if type(heartbeat.get("running")) is not bool:
            raise ExportInputError("runtime heartbeat has no running flag")
        if "fleet_manifest_sha256" in heartbeat:
            checksum = heartbeat["fleet_manifest_sha256"]
            if (heartbeat.get("run_id") != run_id or not isinstance(checksum, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
                raise ExportInputError("runtime heartbeat has invalid fleet manifest provenance")
            loaded_manifest_sha256 = checksum
            if manifest_pin is not None and manifest_pin != checksum:
                raise ExportInputError("the pinned fleet manifest differs from the file the supervisor "
                                       "loaded; restore the original pinned file before exporting")
        heartbeat_at, running = _utc(heartbeat["updated_at"]), heartbeat["running"]
        age = (now - stamp).total_seconds()
        observation = ("future" if age < -FUTURE_TOLERANCE_SECONDS
                       else "stale" if age > max_age else "current")
    run = _Run(root=root, run_id=run_id, targets=targets,
               heartbeat_at=heartbeat_at, running=running,
               stop_requested=_exists(root / "STOP"), observation=observation,
               manifest_pin=manifest_pin, loaded_manifest_sha256=loaded_manifest_sha256)
    if observation != "current":
        run.warnings.add(f"supervisor_heartbeat_{observation}:{run.key}")
    return run


def _effective_stage_plan(effective: dict[str, Any], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    stages = effective.get("stages")
    if not isinstance(stages, list) or any(
        not isinstance(item, dict) or type(item.get("stage")) is not int for item in stages
    ):
        # Strictly int: True == 1 and 1.0 == 1 would pass the position check below.
        raise _RowInvalid("malformed_ledger")
    if [(item.get("stage"), item.get("key")) for item in stages] != list(enumerate(keys, 1)):
        raise _RowInvalid("stage_key_mismatch")
    plan = []
    for item in stages:
        applicability = item.get("applicability")
        if applicability not in {"enabled", "blocked", "not_applicable"}:
            raise _RowInvalid("malformed_ledger")
        mandatory = item["key"] in REQUIRED_OUTPUTS
        if mandatory and applicability != "enabled":
            raise _RowInvalid("mandatory_stage_not_enabled")
        plan.append({"stage": item["stage"], "stage_key": item["key"], "mandatory": mandatory,
                     "applicability": applicability,
                     "_reason_recorded": bool(item.get("applicability_reason"))})
    return plan


def _pinned_version(ledger: dict[str, Any], effective: dict[str, Any], cycle: int) -> str:
    """Mirror kg_microbe_progress._cycle_version with distinct, row-scoped error codes."""
    version = effective.get("parent_version")
    if version not in KNOWN_PARENT_VERSIONS:
        raise _RowInvalid("unsupported_parent_version")
    versions = ledger.get("cycle_versions", {})
    if not isinstance(versions, dict):
        raise _RowInvalid("malformed_ledger")
    declared = ledger.get("parent_version", version)
    recorded = versions.get(str(cycle), version)
    if declared != version or recorded != version:
        raise _RowInvalid("cycle_version_conflict")
    return str(version)


def _record_version(ledger: dict[str, Any], record: dict[str, Any]) -> str:
    """A closure record's parent version through kg_microbe_progress._cycle_version.

    The supervisor's record_stage_key prefers the ledger's cycle history over the
    record's own parent_version; _cycle_version requires them to agree when both
    exist, so the answer matches whenever the supervisor's is unambiguous.
    """
    versions = ledger.get("cycle_versions", {})
    if not isinstance(versions, dict):
        raise _RowInvalid("malformed_ledger")
    candidates = []
    if "parent_version" in record:
        candidates.append(record["parent_version"])
    if str(record.get("cycle", 1)) in versions:
        candidates.append(versions[str(record.get("cycle", 1))])
    if any(not isinstance(value, str) for value in candidates):
        raise _RowInvalid("malformed_ledger")
    if any(value not in KNOWN_PARENT_VERSIONS for value in candidates):
        raise _RowInvalid("unsupported_parent_version")
    try:
        return _cycle_version(ledger, record)
    except ProgressError as error:
        raise _RowInvalid("cycle_version_conflict") from error


def _record_stage_key(ledger: dict[str, Any], record: dict[str, Any]) -> str | None:
    """Mirror the supervisor's record_stage_key: stage_key, evidence, then cycle version."""
    if record.get("stage_key"):
        if not isinstance(record["stage_key"], str):
            raise _RowInvalid("malformed_ledger")
        return str(record["stage_key"])
    evidence = record.get("goal_evidence_snapshot")
    if evidence:
        try:
            return evidence_stage_key(evidence)
        except (WorkflowError, AttributeError, TypeError) as error:
            raise _RowInvalid("malformed_ledger") from error
    keys = stage_keys_for_version(_record_version(ledger, record))
    stage = record.get("stage")
    return keys[stage - 1] if type(stage) is int and 0 < stage <= len(keys) else None


def _completed(ledger: dict[str, Any]) -> list[dict[str, Any]]:
    records = ledger.get("completed_stages", [])
    if not isinstance(records, list) or any(
        not isinstance(record, dict) or not isinstance(record.get("verification"), dict)
        for record in records
    ):
        raise _RowInvalid("malformed_ledger")
    return records


def _read_scope(path: Path) -> tuple[str, dict[str, Any] | None]:
    try:
        if not _exists(path):
            return "absent", None
        return "present", read_json(path)
    except (ProgressError, OSError):
        return "invalid", None


def _scope(row_dir: Path, ledger: dict[str, Any], cycle: int, on_stage1: bool, field_name: str,
           archive_name: str) -> tuple[str, dict[str, Any] | None, str | None]:
    """Return (state, scope, origin) for the current cycle's frozen stage-1 scope."""
    archive_state, archive = _read_scope(row_dir / "cycles" / f"cycle-{cycle:06d}" / archive_name)
    if archive_state == "invalid":
        return "invalid", None, None
    live = ledger.get(field_name)
    if on_stage1 and live is not None:
        if not isinstance(live, dict) or (archive is not None and archive != live):
            return "invalid", None, None
        return "present", live, "ledger"
    if archive is not None:
        return "present", archive, "archive"
    return "absent", None, None


def _inventory(row_dir: Path, ledger: dict[str, Any], github: str, version: str, cycle: int,
               stage_key: str | None, warnings: set[str], scope_tag: str
               ) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    """Stage-1 issue and PR inventory status; also returns the PR scope for the limit."""
    issues: dict[str, Any] = {"state": "absent", "count": None, "frozen_at": None, "sha256": None}
    prs: dict[str, Any] = {"state": "absent", "count": None, "non_draft_count": None,
                           "frozen_at": None, "sha256": None}
    if version not in {"2.0.0", MAINTENANCE_PARENT_VERSION}:
        issues["state"] = prs["state"] = "not_applicable_parent_version"
        return {"issues": issues, "prs": prs}, None, None
    on_stage1 = stage_key == "open_issue_triage"
    pending = on_stage1 and bool(ledger.get("freshness_initial_pending"))
    pr_snapshot: dict[str, Any] | None = None
    pr_origin: str | None = None
    if pending:
        issues["state"] = "pending_freshness"
    else:
        state, scope, _ = _scope(row_dir, ledger, cycle, on_stage1, "issue_scope", "issue-scope.json")
        if state == "present" and scope is not None:
            try:
                snapshot = validate_frozen_issue_scope(scope, github)
                issues.update(state="frozen", count=len(snapshot["issues"]),
                              frozen_at=_utc(snapshot["frozen_at"]), sha256=scope["sha256"])
            except (WorkflowError, ValueError, TypeError, KeyError, AttributeError):
                state = "invalid"
        if state == "invalid":
            issues["state"] = "invalid"
            warnings.add(f"frozen_scope_invalid:{scope_tag}")
    if version != MAINTENANCE_PARENT_VERSION:
        prs["state"] = "not_required_parent_2_0"
    elif pending:
        prs["state"] = "pending_freshness"
    else:
        state, scope, origin = _scope(row_dir, ledger, cycle, on_stage1, "pr_scope", "pr-scope.json")
        if state == "present" and scope is not None:
            try:
                snapshot = validate_frozen_pr_scope(scope, github)
                rows = snapshot["prs"]
                prs.update(state="frozen", count=len(rows),
                           non_draft_count=sum(1 for item in rows if item["is_draft"] is False),
                           frozen_at=_utc(snapshot["frozen_at"]), sha256=scope["sha256"])
                pr_snapshot, pr_origin = snapshot, origin
            except (WorkflowError, ValueError, TypeError, KeyError, AttributeError):
                state = "invalid"
        if state == "invalid":
            prs["state"] = "invalid"
            pr_origin = "invalid"
            warnings.add(f"frozen_scope_invalid:{scope_tag}")
    return {"issues": issues, "prs": prs}, pr_snapshot, pr_origin


def resolve_open_pr_limit(key: str, manifest: FleetManifest) -> tuple[int, str]:
    """In-memory equivalent of pr_maintenance_remote.resolve_limit (parity-tested).

    The target's GitHub identity, including claw's exact one, was checked when
    the runtime config was read, against this same manifest object.
    """
    default = PR_MAINTENANCE_POLICY["default_open_pr_limit"]
    if key == CLAW_KEY:
        return default, "default"
    limit = manifest.get(key).open_pr_limit
    return (default, "default") if limit is None else (limit, "manifest")


def _open_pr_limit(key: str, version: str, pr_snapshot: dict[str, Any] | None,
                   pr_origin: str | None, manifest: FleetManifest) -> dict[str, Any]:
    if version != MAINTENANCE_PARENT_VERSION:
        return {"value": None, "source": "not_applicable_parent_version", "frozen": False}
    if pr_origin == "invalid":
        return {"value": None, "source": "invalid_frozen_scope", "frozen": False}
    if pr_snapshot is not None:
        source = pr_snapshot["limit_source"] if pr_origin == "ledger" else "archived_stage1_scope"
        return {"value": pr_snapshot["open_non_draft_limit"], "source": source, "frozen": True}
    value, source = resolve_open_pr_limit(key, manifest)
    return {"value": value, "source": source, "frozen": False}


def _budget(ledger: dict[str, Any], records: list[dict[str, Any]], version: str, cycle: int,
            stage: int, stage_key: str | None, inventory: dict[str, Any], warnings: set[str],
            scope_tag: str, now: datetime) -> dict[str, Any]:
    result: dict[str, Any] = {"state": "not_started", "selected_group_count": None,
                              "limit_seconds": None, "started_at": None, "ended_at": None,
                              "elapsed_seconds": None}
    if version not in {"2.0.0", MAINTENANCE_PARENT_VERSION}:
        result["state"] = "not_applicable_parent_version"
        return result
    if stage == 0:
        return result
    if stage_key == "open_issue_triage":
        if inventory["issues"]["state"] in {"frozen", "invalid"}:
            result["state"] = "unobservable"
        saved = ledger.get("deferred_budget")
        live = live_deferred_budget(ledger, saved, now)
        if inventory["issues"]["state"] == "frozen" and live is not None and live == saved:
            count = len(live["selected_group_ids"])
            limit = live["limit_seconds"]
            result.update(state="not_started", selected_group_count=count, limit_seconds=limit)
            if count:
                elapsed = int((now - _parse_time(live["started_at"])).total_seconds())
                result.update(state="active", started_at=_utc(live["started_at"]),
                              elapsed_seconds=elapsed, remaining_seconds=max(0, limit - elapsed))
        return result
    closure = next((record for record in reversed(records)
                    if record.get("cycle", 1) == cycle
                    and _record_stage_key(ledger, record) == "open_issue_triage"), None)
    if closure is None:
        result["state"] = "no_verified_closure"
        return result
    try:
        evidence = closure["goal_evidence_snapshot"]
        if evidence.get("outcome") == "blocked":
            # The supervisor refuses to close a goal holding critical/high blockers,
            # so a verified blocked triage closure contradicts its own gate.
            raise ValueError("verified triage closure cannot be blocked")
        budget = evidence["issue_triage"]["budget"]
        limit, selected = budget["limit_seconds"], budget["selected_group_ids"]
        if type(limit) is not int or limit < 0 or not isinstance(selected, list):
            raise ValueError("invalid budget")
        result.update(limit_seconds=limit, selected_group_count=len(selected))
        if selected:
            start, end = _parse_time(budget["started_at"]), _parse_time(budget["ended_at"])
            if end < start:
                raise ValueError("budget window ends before it starts")
            result.update(state="consumed", started_at=_utc(budget["started_at"]),
                          ended_at=_utc(budget["ended_at"]),
                          elapsed_seconds=int((end - start).total_seconds()))
        elif isinstance(budget.get("unused_reason"), str) and budget["unused_reason"].strip():
            result["state"] = "unused"
        else:
            raise ValueError("unused budget has no reason")
    except (KeyError, TypeError, AttributeError, ValueError):
        warnings.add(f"verified_budget_invalid:{scope_tag}")
        return {**{name: None for name in result}, "state": "invalid"}
    return result


def _obligations(ledger: dict[str, Any], records: list[dict[str, Any]], version: str,
                 status: dict[str, Any] | None, run: _Run, now: datetime, max_age: int,
                 warnings: set[str], scope_tag: str) -> dict[str, Any]:
    predecessor = records[-1] if records else None
    subject_version = version
    goal = None
    verified_at: str | None = None
    outcome: str | None = None
    if predecessor is not None:
        subject_version = _record_version(ledger, predecessor)
        cycle, stage = predecessor.get("cycle", 1), predecessor.get("stage")
        # Stage 0 closes adopted work before stage 1: the supervisor accepts
        # initial_stage 0 and advance records its closure. A legacy ledger has four goals.
        final_stage = (LEGACY_LEDGER_STAGE_COUNT if ledger.get("schema_version") == 1
                       else len(stage_keys_for_version(subject_version)))
        if (type(cycle) is not int or cycle < 1 or type(stage) is not int
                or not 0 <= stage <= final_stage):
            raise _RowInvalid("malformed_ledger")
        goal = {"cycle": cycle, "stage": stage, "parent_version": subject_version}
        verification = predecessor["verification"]
        if verification.get("status") in {"merged", "no_changes"}:
            try:
                _parse_time(verification.get("verified_at"))
            except ValueError as error:
                raise _RowInvalid("malformed_ledger") from error
            outcome, verified_at = verification["status"], _utc(verification["verified_at"])

    def item(step: str, *, required: bool = True, reason: str | None = None) -> dict[str, Any]:
        if outcome == "no_changes" and step in NO_CHANGE_EXEMPT_STEPS:
            required, reason = False, "no_change_closure"
        if not required:
            return {"step": step, "required": False, "status": "not_required", "reason": reason,
                    "evidence_at": None, "observed_at": None}
        # Only the predecessor's verified closure can satisfy a step; the current
        # goal's own obligations are pending until its closure is verified.
        verified = outcome is not None
        return {"step": step, "required": True, "status": "verified" if verified else "pending",
                "reason": reason, "evidence_at": verified_at if verified else None,
                "observed_at": None}

    steps = CLOSURE_STEPS if subject_version == MAINTENANCE_PARENT_VERSION else LEGACY_CLOSURE_STEPS
    remote = [item(name if name != "delete_branch" else "delete_branch.remote")
              for name in steps if name != "delete_worktree"]
    local = [
        item("delete_branch.local"),
        item("delete_worktree", required="delete_worktree" in steps,
             reason=None if "delete_worktree" in steps else "parent_version"),
        item("checkout_ready"),
        _durability_item(status, now, max_age),
    ]
    unobserved = run.host_unobserved() or local[3]["reason"] == "host_unobserved"
    if unobserved:
        for entry in local:
            if entry["status"] != "not_required":
                entry.update(status="unknown", reason="host_unobserved", evidence_at=None)
        warnings.add(f"local_cleanup_unverifiable:{run.key}")
    elif local[3]["reason"] == "durability_alert":
        warnings.add(f"durability_alert:{scope_tag}")
    elif local[3]["status"] != "verified":
        # not_observed, not_collected, durability_unknown or durability_invalid:
        # nothing was found wrong, but nothing was verified either.
        warnings.add(f"durability_unverified:{scope_tag}")
    return {"goal": goal, "remote": remote, "local": local}


def _durability_item(status: dict[str, Any] | None, now: datetime, max_age: int) -> dict[str, Any]:
    entry: dict[str, Any] = {"step": "session_durability", "required": True, "status": "unknown",
                             "reason": None, "evidence_at": None, "observed_at": None}
    if status is None:
        entry["reason"] = "not_observed"
        return entry
    observation = status.get("session_durability")
    if observation is None:
        entry["reason"] = "not_collected"
        return entry
    try:
        summary = public_summary(observation)
        observed = _parse_time(summary["observed_at"])
    except (ValueError, TypeError, AttributeError):
        entry["reason"] = "durability_invalid"
        return entry
    age = (now - observed).total_seconds()
    if age > max_age or age < -FUTURE_TOLERANCE_SECONDS:
        entry["reason"] = "host_unobserved"
        return entry
    entry["observed_at"] = _utc(summary["observed_at"])
    if summary["status"] == "healthy":
        entry["status"] = "verified"
    elif summary["status"] == "alert":
        entry.update(status="pending", reason="durability_alert")
    else:
        entry["reason"] = "durability_unknown"
    return entry


def _status_file(row_dir: Path, run: _Run, key: str) -> dict[str, Any] | None:
    path = row_dir / "status.json"
    try:
        if not _exists(path):
            return None
        status = read_json(path)
        _parse_time(status.get("updated_at"))
    except (ProgressError, ValueError, OSError) as error:
        raise _RowInvalid("unreadable_status") from error
    if status.get("run_id") != run.run_id or status.get("repository_key") != key:
        raise _RowInvalid("identity_mismatch")
    return status


def _tick_agrees(status: dict[str, Any], ledger: dict[str, Any], cycle: int, stage: int) -> bool:
    """True when a tick records the ledger's own cycle, stage and phase, and, for a
    tick that carries a blocker, its reason (#1328, #1335).

    The supervisor copies the tick's cycle and stage from the ledger and writes
    the ledger's phase and blocked_reason and the tick's phase and decision from
    one decision object, so in steady state they always agree. A blocker is the
    one thing a tick records that the ledger does not, so only a blocker tick's
    reason must match: it tells a freshness hold from a later block of the same
    phase. Any other tick contributes only its phase, so a changed reason (a
    readiness or observation text) does not supersede it. Values are compared
    raw and type-strict (True is not stage 1); the reason is compared here and
    never emitted.
    """
    decision = status.get("decision")
    if not isinstance(decision, dict):
        return False
    tick = (status.get("cycle"), status.get("stage"), status.get("phase"), decision.get("reason"))
    saved = (cycle, stage, ledger.get("phase"), ledger.get("blocked_reason"))
    if decision.get("blocker") is None:
        # Not a blocker tick: its own reason stands in for the ledger's (#1335).
        saved = saved[:3] + (decision.get("reason"),)
    return all(type(left) is type(right) and left == right for left, right in zip(tick, saved))


def _latest_tick(status: dict[str, Any] | None, ledger: dict[str, Any], cycle: int, stage: int,
                 observed: datetime, now: datetime) -> dict[str, Any] | None:
    """The supervisor's latest status.json tick, unless a later pass superseded it.

    Each sweep stamps the ledger's last_observed_at and saves the ledger, scans
    session durability, and only then rewrites status.json with a later
    updated_at. Until that write, status.json still holds the previous sweep's
    tick, older than the observation. That older tick is reported when it agrees
    with the ledger (same cycle, stage and phase, and the same reason when it
    carries a blocker): it carries nothing the ledger contradicts, so the row,
    its blocker and state_revision do not change mid-sweep (#1328, #1335). An
    older tick that disagrees was superseded and cannot
    hold the row (#1320). A newer tick is reported whatever it records, so an
    unexplained newer tick (a ledger the supervisor did not save) still holds. A
    tick dated in the future makes the row state_invalid.
    """
    if status is None:
        return None
    updated = _parse_time(status["updated_at"])
    if (now - updated).total_seconds() < -FUTURE_TOLERANCE_SECONDS:
        raise _RowInvalid("future_observation")
    if updated <= observed and not _tick_agrees(status, ledger, cycle, stage):
        return None
    phase = status.get("phase")
    decision = status.get("decision")
    raw = decision.get("blocker") if isinstance(decision, dict) else None
    blocker = None if raw is None else (
        "repository_freshness_hold" if raw == "repository_freshness" else "unknown")
    return {"phase": phase if isinstance(phase, str) and phase in PHASES else "unknown",
            "blocker": blocker, "observed_at": _utc(status["updated_at"])}


def _row(run: _Run, target: dict[str, Any], now: datetime, max_age: int,
         manifest: FleetManifest, warnings: set[str]) -> dict[str, Any]:
    key = target["repository_key"]
    tag = f"{run.key}/{key}"
    row_dir = run.root / key
    try:
        # Every filesystem look at the row is row-scoped: an unreadable target
        # directory must not abort the sibling rows (or print its path).
        if _exists(row_dir) and (row_dir.resolve() != row_dir or not row_dir.is_dir()):
            return _row_skeleton(key, run.key, "state_invalid", "unreadable_ledger")
        if not _exists(row_dir / "ledger.json"):
            return _row_skeleton(key, run.key, "not_initialized", "ledger_absent")
        ledger = read_json(row_dir / "ledger.json")
    except (ProgressError, OSError, RuntimeError):  # RuntimeError: a symlink loop on Python < 3.13
        return _row_skeleton(key, run.key, "state_invalid", "unreadable_ledger")
    row_warnings: set[str] = set()
    try:
        row = _ok_row(run, target, ledger, row_dir, now, max_age, manifest, row_warnings, tag)
    except _RowInvalid as invalid:
        return _row_skeleton(key, run.key, "state_invalid", invalid.code)
    except (TypeError, AttributeError, KeyError, ValueError, OSError, RecursionError):
        # A parseable ledger, status or scope of an unexpected shape is row-scoped
        # corruption: report it and keep exporting the sibling rows. RecursionError:
        # JSON nested deeper than the interpreter can walk loads, then fails in a
        # digest or copy of it (#1323).
        return _row_skeleton(key, run.key, "state_invalid", "malformed_ledger")
    warnings.update(row_warnings)
    return row


def _ok_row(run: _Run, target: dict[str, Any], ledger: dict[str, Any], row_dir: Path,
            now: datetime, max_age: int, manifest: FleetManifest, warnings: set[str],
            tag: str) -> dict[str, Any]:
    key, github = target["repository_key"], target["github_repository"]
    if ledger.get("run_id") != run.run_id or ledger.get("repository_key") != key:
        raise _RowInvalid("identity_mismatch")
    schema_version = ledger.get("schema_version")
    if schema_version not in {1, 2} or type(schema_version) is not int:
        raise _RowInvalid("unsupported_ledger_schema")
    cycle = ledger.get("cycle", 1)
    if type(cycle) is not int or cycle < 1:
        raise _RowInvalid("invalid_cycle")
    stage = ledger.get("stage")
    if type(stage) is not int:
        raise _RowInvalid("stage_out_of_range")
    legacy = schema_version == 1
    plan: list[dict[str, Any]]
    effective: dict[str, Any] = {}
    workflow_sha: str | None = None
    portable: str | None = None
    if legacy:
        version = "1.0.0"
        stage_count = LEGACY_LEDGER_STAGE_COUNT
        if not 0 <= stage <= stage_count + 1:
            raise _RowInvalid("stage_out_of_range")
        plan = [{"stage": number, "stage_key": name, "mandatory": name in REQUIRED_OUTPUTS,
                 "applicability": "unknown", "_reason_recorded": False}
                for number, name in enumerate(LEGACY_STAGE_KEYS[:stage_count], 1)]
    else:
        workflow = ledger.get("workflow")
        if (not isinstance(workflow, dict) or not isinstance(workflow.get("effective"), dict)
                or digest(workflow["effective"]) != workflow.get("sha256")):
            raise _RowInvalid("workflow_pin_mismatch")
        effective, workflow_sha = workflow["effective"], workflow["sha256"]
        version = _pinned_version(ledger, effective, cycle)
        keys = stage_keys_for_version(version)
        stage_count = len(keys)
        plan = _effective_stage_plan(effective, keys)
        closure_policy = effective.get("closure_policy")
        expected = CLOSURE_STEPS if version == MAINTENANCE_PARENT_VERSION else LEGACY_CLOSURE_STEPS
        if not isinstance(closure_policy, dict) or closure_policy.get("steps") != list(expected):
            raise _RowInvalid("closure_policy_mismatch")
        if not 0 <= stage <= stage_count:
            raise _RowInvalid("stage_out_of_range")
        try:
            portable = portable_effective_digest(effective)
        except WorkflowError as error:
            raise _RowInvalid("workflow_pin_mismatch") from error
    try:
        observed = _parse_time(ledger.get("last_observed_at"))
    except ValueError as error:
        raise _RowInvalid("invalid_observation") from error
    age = (now - observed).total_seconds()
    if age < -FUTURE_TOLERANCE_SECONDS:
        raise _RowInvalid("future_observation")
    records = _completed(ledger)
    status_file = _status_file(row_dir, run, key)
    current = plan[stage - 1] if 1 <= stage <= len(plan) else None
    stage_key: str | None = current["stage_key"] if current else None
    phase = ledger.get("phase")
    phase = phase if isinstance(phase, str) and phase in PHASES else "unknown"
    latest = _latest_tick(status_file, ledger, cycle, stage, observed, now)
    blocker = _blocker(ledger.get("blocked_reason"), phase)
    reasons = []
    if phase in HELD_PHASES:
        reasons.append("held_phase")
    if latest is not None and latest["phase"] in HELD_PHASES:
        reasons.append("latest_tick_held_phase")
    if latest is not None and latest["blocker"] == "repository_freshness_hold":
        blocker = "repository_freshness_hold"
        reasons.append("repository_freshness_hold")
    if run.stop_requested:
        reasons.append("stop_requested")
    if ledger.get("policy_notification_required") is True:
        reasons.append("policy_notification_required")
    if legacy and stage > LEGACY_LEDGER_STAGE_COUNT:
        reasons.append("legacy_migration_required")
    stale = age > max_age
    if stale:
        warnings.add(f"stale_observation:{tag}")
    if reasons:
        warnings.add(f"held:{tag}")
    inventory, pr_snapshot, pr_origin = _inventory(row_dir, ledger, github, version, cycle,
                                                   stage_key, warnings, tag)
    freshness = ledger.get("repository_freshness")
    pre_goal = freshness.get("pre_goal") if isinstance(freshness, dict) else None
    last = records[-1]["verification"] if records else {}
    return {
        "repository_key": key, "run_key": run.key, "state": "ok", "error_code": None,
        "cycle": cycle, "parent_version": version, "stage": stage, "stage_key": stage_key,
        "stage_count": stage_count,
        "mandatory_stage": bool(current and current["mandatory"]),
        "applicability": (
            {"value": "unknown", "reason_recorded": False} if legacy
            else None if current is None
            else {"value": current["applicability"], "reason_recorded": current["_reason_recorded"]}
        ),
        "stage_plan": [{name: value for name, value in entry.items() if not name.startswith("_")}
                       for entry in plan],
        "status": {"phase": phase, "blocker_code": blocker,
                   "awaiting_goal": ledger.get("awaiting_goal") is True,
                   "held": bool(reasons), "hold_reasons": reasons, "stale": stale,
                   "latest_tick": latest},
        "pinning": {"parent_version": version,
                    "is_current_parent": version == MAINTENANCE_PARENT_VERSION,
                    "pending_next_profile": bool(target.get("workflow_next_profile_path")),
                    "pending_parent_migration": bool(target.get("workflow_parent_migration"))},
        "effective_profile_hash": portable,
        "workflow_sha256": workflow_sha,
        "open_pr_limit": _open_pr_limit(key, version, pr_snapshot, pr_origin, manifest),
        "stage1_inventory_status": inventory,
        "stage1_budget_state": _budget(ledger, records, version, cycle, stage, stage_key,
                                       inventory, warnings, tag, now),
        "closure_obligations": _obligations(ledger, records, version, status_file, run, now,
                                            max_age, warnings, tag),
        "revision": {
            "parent_revision": _sha40(effective.get("parent_revision")),
            "repository_baseline_head": _sha40(ledger.get("baseline_head")),
            "freshness_fetched_head": _sha40(pre_goal.get("after"))
            if isinstance(pre_goal, dict) else None,
            "last_verified_head": _sha40(last.get("merge_commit_sha")
                                         if last.get("status") == "merged" else last.get("head_sha")),
        },
        "observed_at": _utc(ledger["last_observed_at"]),
    }


def build_export(runtimes: list[Path], *, manifest: FleetManifest, now: datetime,
                 repository_keys: list[str] | None = None,
                 public: bool = False, max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
                 ) -> tuple[dict[str, Any], int]:
    """Build and validate the export document and return it with its exit code.

    Raises ExportInputError (exit 1) for anything that makes the runtime
    identity untrustworthy; row-scoped corruption is reported in the row. A
    runtime whose config pins a manifest is refused unless that file's bytes are
    the bytes parsed by the fleet loader: identities and the unfrozen open-PR limit
    must come from the same manifest the supervisor used. Runtimes whose pins
    differ from each other cannot share one export and are refused with their
    own message. An unpinned supervisor's heartbeat identifies its loaded
    default. A mixed export requires this provenance for each unpinned run.
    """
    if now.utcoffset() is None:
        raise ExportInputError("export time requires a timezone")
    if type(max_age_seconds) is not int or max_age_seconds < 1:
        raise ExportInputError("max-age-seconds must be a positive integer")
    if not runtimes:
        raise ExportInputError("at least one runtime is required")
    try:
        now = now.astimezone(timezone.utc)
    except OverflowError as error:
        raise ExportInputError("export time is outside the representable UTC range") from error
    selected = None
    if repository_keys:
        unknown = [key for key in repository_keys if key != CLAW_KEY and key not in manifest.mechs]
        if unknown:
            raise ExportInputError(f"unknown repository key: {unknown[0]}")
        selected = set(repository_keys)
    allowed = set(manifest.public().keys) if public else {CLAW_KEY, *manifest.keys}
    if selected is not None:
        excluded = [key for key in (CLAW_KEY, *manifest.keys) if key in selected and key not in allowed]
        if excluded:
            # A warning would put a key the projection hides into the document; the
            # key echoed is the caller's own validated argument.
            raise ExportInputError(f"requested repository key is outside this projection: {excluded[0]}")
        allowed &= selected
    runs: list[_Run] = []
    for runtime in runtimes:
        run = _load_run(Path(runtime), manifest, now, max_age_seconds)
        if any(existing.key == run.key for existing in runs):
            raise ExportInputError("two runtimes belong to the same supervisor run")
        runs.append(run)
    pins = {run.manifest_pin for run in runs if run.manifest_pin is not None}
    if len(pins) > 1:
        # No single --manifest has the bytes of two different pins (#1324).
        raise ExportInputError("runtimes pin fleet manifests with different bytes; export them "
                               "separately, using --manifest for each pinned file")
    defaults = {run.loaded_manifest_sha256 for run in runs if run.manifest_pin is None}
    if None in defaults and (pins or len(defaults) > 1):
        raise ExportInputError("an unpinned runtime has no recorded default fleet manifest digest; "
                               "export it separately with the manifest its supervisor used")
    defaults.discard(None)
    if len(defaults | pins) > 1:
        raise ExportInputError("a supervisor's recorded default fleet manifest differs from another runtime's manifest; "
                               "check KG_MICROBE_FLEET_MANIFEST and export them separately "
                               "with their respective manifests")
    if defaults and manifest.source_sha256 not in defaults:
        raise ExportInputError("the export manifest differs from the supervisor's recorded default; "
                               "check KG_MICROBE_FLEET_MANIFEST or pass the original file with --manifest")
    if pins:
        if manifest.source_sha256 is None:
            raise ExportInputError("pinned runtimes require a fleet manifest with a source digest")
        if pins != {manifest.source_sha256}:
            raise ExportInputError("a runtime config pins a fleet manifest whose bytes differ from the "
                                   "loaded manifest; pass the pinned file with --manifest")
    # A run is in scope only through a selected target; a run the projection
    # hides contributes no runs[] entry, no heartbeat warning and no exit code.
    visible = [run for run in runs
               if any(target["repository_key"] in allowed for target in run.targets)]
    warnings: set[str] = set()
    rows: list[dict[str, Any]] = []
    for run in visible:
        warnings.update(run.warnings)
        for target in run.targets:
            if target["repository_key"] not in allowed:
                continue
            row = _row(run, target, now, max_age_seconds, manifest, warnings)
            if row["state"] != "ok":
                warnings.add(f"row_{row['state']}:{run.key}/{row['repository_key']}")
            rows.append(row)
    order = {CLAW_KEY: -1, **{key: index for index, key in enumerate(manifest.keys)}}
    rows.sort(key=lambda row: (order[row["repository_key"]], row["run_key"]))
    if selected is not None:
        # A requested key no given runtime supervises is reported beside the rows
        # that exist rather than discarding them; it is inside the projection.
        present = {row["repository_key"] for row in rows}
        warnings.update(f"requested_key_unsupervised:{key}" for key in allowed - present)
    if not rows:
        # A document without a row describes no goal cycle, so it never exits 0.
        warnings.add("no_rows_selected")
    supervised = {row["repository_key"] for row in rows}
    supervised |= {target["repository_key"] for run in visible for target in run.targets}
    unsupervised = [key for key in manifest.keys if key in allowed and key not in supervised]
    ok_times = [row["observed_at"] for row in rows if row["state"] == "ok"]
    oldest = min(ok_times, key=_parse_time) if ok_times else None
    codes = {warning.split(":", 1)[0] for warning in warnings}
    exit_code = 2 if codes & PARTIAL_FAILURE_WARNINGS else 3 if warnings else 0
    document = {
        "schema_version": SCHEMA_VERSION, "export": EXPORT_NAME, "exported_at": now.isoformat(),
        "observed_at": oldest, "state_revision": state_revision(rows),
        "exporter": {"package_version": _package_version(),
                     "known_parent_version": MAINTENANCE_PARENT_VERSION,
                     "known_parent_sha256": hashlib.sha256(PARENT_PATH.read_bytes()).hexdigest()},
        "network": "none", "complete": exit_code != 2, "warnings": sorted(warnings),
        "runs": [{"run_key": run.key, "supervisor": {
            "heartbeat_at": run.heartbeat_at, "running": run.running,
            "stop_requested": run.stop_requested, "observation": run.observation}}
            for run in sorted(visible, key=lambda item: item.key)],
        "unsupervised_repository_keys": unsupervised,
        "repositories": copy.deepcopy(rows),
    }
    validate_document(document)
    return document, exit_code


_ABSOLUTE_PATH = re.compile(r"(?<![\w.~-])/[^\s'\":,;()\[\]]+")


def _error_text(error: BaseException) -> str:
    """One stderr line that never carries an absolute path: an OSError keeps its
    reason and the file's name; other messages have absolute paths cut to names."""
    if isinstance(error, OSError):
        reason = error.strerror or type(error).__name__
        filename = error.filename
        if isinstance(filename, (str, bytes, os.PathLike)):
            return f"{reason} ({Path(os.fsdecode(filename)).name})"
        return reason
    return _ABSOLUTE_PATH.sub(lambda match: Path(match.group()).name or "/", str(error))


def refuse_output_inside_runtime(output: Path, runtimes: list[Path]) -> Path:
    """Return the path to write, refusing one whose directory is, or is inside, a runtime.

    The returned path is the output's resolved parent plus its own name, and it
    is what the writer receives, so the path checked is the path written:
    ``<runtime>/../elsewhere`` is outside, and ``<runtime>/missing/../..`` cannot
    make the writer create ``missing`` inside the runtime. Its existing
    ancestors are compared by device and inode, never by spelling: a
    case-variant path on a case-insensitive filesystem or a symlinked ancestor
    names the same directory under another string.
    """
    protected = set()
    for runtime in runtimes:
        try:
            info = os.stat(Path(runtime).absolute())
        except OSError as error:
            raise ExportInputError("runtime must be an existing directory without symlink aliases") from error
        protected.add((info.st_dev, info.st_ino))
    try:
        target = output.parent.resolve() / output.name
    except (OSError, RuntimeError) as error:
        raise ExportInputError("cannot verify that the output is outside every runtime") from error
    for candidate in (target, *target.parents):
        try:
            info = os.stat(candidate)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            raise ExportInputError("cannot verify that the output is outside every runtime") from error
        if (info.st_dev, info.st_ino) in protected:
            raise ExportInputError("output must not be inside a supervisor runtime")
    return target


def _load_manifest(path: Path | None) -> FleetManifest:
    """Load the fleet manifest; a failure names only the file, never its directory or content."""
    try:
        return load_fleet_manifest(path)
    except (ValueError, OSError, RuntimeError) as error:
        name = Path(path).name if path is not None else "default fleet manifest"
        raise ExportInputError(f"fleet manifest cannot be loaded ({name})") from error


class _Parser(argparse.ArgumentParser):
    """A usage error is input error 1, never 2, which means a partial export (#153)."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def build_parser(prog: str = "kg-microbe-workflows cycle-status-export") -> argparse.ArgumentParser:
    parser = _Parser(prog=prog, description="Export saved supervisor goal-cycle state as JSON "
                     "(schema_version 1); read-only, offline and deterministic.")
    parser.add_argument("--runtime", type=Path, action="append", required=True,
                        help="supervisor runtime directory; repeatable")
    parser.add_argument("--repository-key", action="append", default=[],
                        help="limit rows to this repository key; repeatable")
    parser.add_argument("--manifest", type=Path,
                        help="fleet manifest (default: KG_MICROBE_FLEET_MANIFEST, else the packaged "
                             "one); a runtime config that pins one must pin a file with the same bytes, "
                             "so runtimes pinning different manifests are exported separately")
    parser.add_argument("--public", action="store_true",
                        help="project rows to the manifest's public membership")
    parser.add_argument("--now", help="timezone-aware export time (default: current UTC)")
    parser.add_argument("--max-age-seconds", type=int, default=DEFAULT_MAX_AGE_SECONDS,
                        help="staleness bound for observations (default: 900)")
    parser.add_argument("--output", type=Path,
                        help="write atomically to this file instead of stdout; refused inside a runtime")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        now = datetime.now(timezone.utc) if args.now is None else _parse_time(args.now)
        output = None
        if args.output is not None:
            output = refuse_output_inside_runtime(Path(args.output).absolute(), args.runtime)
            if output.is_symlink():
                raise ExportInputError("refuse to replace a symlink")
        manifest = _load_manifest(args.manifest)
        document, code = build_export(
            args.runtime, manifest=manifest, now=now, repository_keys=args.repository_key, public=args.public,
            max_age_seconds=args.max_age_seconds)
        raw = canonical_bytes(document)
        if output is not None:
            atomic_write_json(output, document)
        else:
            sys.stdout.write(raw.decode())
            sys.stdout.flush()
        return code
    except (ProgressError, WorkflowError, ValueError, OSError) as error:
        print(f"error: {_error_text(error)}", file=sys.stderr)
        return 1
