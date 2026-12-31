"""Protected selection of the ScaleupMech audit route.

Only installed CLAW code can bind the reviewed public inventory to an immutable
registration commit. Historical sources retain their private policy.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import private_scaleup_audit as manual

KEY = "scaleupmech"
# Reviewed source from #1536. No environment, candidate, or visibility override.
PUBLIC_SOURCE: str | None = "80c13d234d7cd0a71878da93797129f46c46121c"
SOURCE_MANIFEST_SHA256 = "f70e323df4a6f2fa1ab8569fa1aa776588ce564b02c941e297e7879350e83795"
PROFILE = "ed670e45d4e24e24d4a808503737f8db221eccedf4f97092b143dfa450efef0d"


def profile(manifest) -> str:
    """Bind the exact consumer, pin location, paths, modes and source contents."""
    consumer = manifest.consumers[KEY]
    payload = [
        manifest.canonical_repository,
        manifest.pin_path,
        consumer.key,
        consumer.github,
        consumer.package_path,
        sorted(
            (a.artifact_id, a.source, a.target, a.sha256, a.mode)
            for a in manifest.artifacts_for(consumer)
        ),
    ]
    return manual.digest(json.dumps(payload, separators=(",", ":")).encode())


def is_public(manifest) -> bool:
    """Reject aliases before any network operation, including mixed-case keys."""
    for key, consumer in manifest.consumers.items():
        if key.casefold() == KEY or consumer.github.casefold() == manual.PRIVATE.casefold():
            manual.require(
                (key, consumer.key, consumer.github, consumer.package_path)
                == (KEY, KEY, manual.PRIVATE, "src/scaleupmech"),
                "source_unverified",
            )
    return (
        KEY in manifest.consumers
        and PUBLIC_SOURCE is not None
        and manual.is_sha(PUBLIC_SOURCE)
        and PUBLIC_SOURCE != manual.load_policy()["source_ref"]
        and profile(manifest) == PROFILE
    )


def private_keys(manifest) -> set[str]:
    return set() if is_public(manifest) or KEY not in manifest.consumers else {KEY}


def public_lane(values: dict):
    """Never mix old private and newly approved public obligations in one run."""
    matching = [m for m in values.values() if is_public(m)]
    if matching:
        manual.require(not any(private_keys(m) for m in values.values()), "source_unverified")
        return matching[0]
    return None


def complete_public_row(manifest, row: dict) -> bool:
    """The public route never grants the all-empty bootstrap exception."""
    if not is_public(manifest):
        return False
    count = len(manifest.artifacts_for(manifest.consumers[KEY]))
    return (
        row.get("key") == KEY and row.get("github") == manual.PRIVATE
        and manual.is_sha(row.get("head")) and row.get("issues") == []
        and type(row.get("expected_artifacts")) is int
        and type(row.get("checked_artifacts")) is int
        and row["checked_artifacts"] == row["expected_artifacts"] == count
        and "pin" in row
        and ((row.get("state") == "audited" and row["pin"] == PUBLIC_SOURCE)
             or (row.get("state") == "tracked" and row["pin"] is None))
    )


def verify_installation(root: Path, head: str, manifest) -> None:
    """Check actual committed files. A partially populated scaffold cannot pass."""
    from .fleet_audit import _head_blob

    manual.require(is_public(manifest) and manual.is_sha(head), "source_unverified")
    manual.require(
        _head_blob(root, head, manifest.pin_path) == ("100644", f"{PUBLIC_SOURCE}\n".encode()),
        "source_unverified",
    )
    consumer = manifest.consumers[KEY]
    for artifact in manifest.artifacts_for(consumer):
        path = artifact.target.replace("{package_path}", consumer.package_path)
        item = _head_blob(root, head, path)
        manual.require(
            item is not None and item[0] == f"100{artifact.mode:03o}"
            and manual.digest(item[1]) == artifact.sha256,
            "source_unverified",
        )
