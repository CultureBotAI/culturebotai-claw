"""Compress verified private M1 replay evidence in place, #1389, 2026-12-09.

Inputs are the pinned original generation manifest and its private reconstructed
MIM tree, supplied with --generation-manifest and --mim-root. Only explicitly enrolled, single-link evidence blobs can be replaced.
JSON output records storage and logical-input verification, without data.
Use plan, canary, batch, then verify. A separate verified decompression copy
can be made using ditto --nohfsCompression --nopreserveHFSCompression.
Installed files retain their logical bytes, mode, ownership and modification
time. Replacing an inode changes its inode number and filesystem change time.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path

from check_mim_sssom_staging_1389 import read_manifest, require
from compare_historical_mim_generation_1389 import ORIGINAL, Inventory

RELATIVE = Path(".temp/current-source-diagnostics-7bcc5a5b-20261126-v1")
CANARY = "evidence-b02e38e64d78d2f4f8cd801eda074e86999f5e1d11796fa19728d49d61ce5ff4.bin"
COMPRESSED = 0x20
MIB = 1024 * 1024


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def metadata(s):
    return s.st_mode, s.st_uid, s.st_gid, s.st_size, s.st_mtime_ns


def original_key(s):
    return s.st_dev, s.st_ino, getattr(s, "st_flags", 0), metadata(s)


def inventory(mim_root, manifest_path):
    scratch = mim_root / RELATIVE
    require(
        sys.platform == "darwin" and scratch.resolve(strict=True) == scratch, "Wrong private tree"
    )
    manifest = read_manifest(manifest_path, ORIGINAL)
    roots = Inventory(manifest)
    pins = {}
    for row in manifest["source_inputs"]:
        repo, rel = roots.locate(row["path"])
        if repo == "mim":
            require(rel not in pins, "Repeated MIM input")
            pins[rel] = row["sha256"]
    require(len(pins) == 29109 and all(pins.values()), "Unexpected original MIM input census")
    return pins


def eligible(mim_root, pins):
    scratch = mim_root / RELATIVE
    entries = []
    for rel, pin in pins.items():
        path = mim_root / rel
        if path.parent != scratch or not re.fullmatch(r"evidence-[0-9a-f]{64}\.bin", path.name):
            continue
        s = path.lstat()
        if (
            stat.S_ISREG(s.st_mode)
            and s.st_nlink == 1
            and s.st_flags == 0
            and s.st_size >= 128 * 1024
        ):
            entries.append((s.st_size, path, pin))
    return sorted(entries, reverse=True)


def verify_all(mim_root, pins):
    total = 0
    for rel, pin in pins.items():
        path = mim_root / rel
        require(digest(path) == pin, "Historical input mismatch: " + rel)
        total += path.stat().st_size
    return {"original_mim_inputs_verified": len(pins), "logical_bytes": total}


def acl(path):
    return subprocess.check_output(["/bin/ls", "-lde", str(path)]).splitlines()[1:]


def install(path, stage, backup, old, candidate, pin):
    os.link(path, backup, follow_symlinks=False)
    require(original_key(backup.lstat()) == original_key(old), "Rollback inode changed")
    try:
        os.replace(stage, path)
        actual = path.lstat()
        require(
            original_key(actual) == original_key(candidate)
            and actual.st_nlink == 1
            and actual.st_blocks == candidate.st_blocks
            and digest(path) == pin,
            "Installed readback failed",
        )
    except BaseException:
        # Release the extra link if the install itself failed and the verified
        # original is still in place. Preserve a recovery link on unknown state.
        current = path.lstat()
        if original_key(backup.lstat()) == original_key(old) and digest(backup) == pin:
            if (current.st_dev, current.st_ino) == (candidate.st_dev, candidate.st_ino):
                os.replace(backup, path)
            elif original_key(current) == original_key(old) and current.st_nlink == 2:
                backup.unlink()
        raise
    backup.unlink()


def compact(scratch, path, pin):
    old = path.lstat()
    require(
        path.parent == scratch
        and stat.S_ISREG(old.st_mode)
        and old.st_nlink == 1
        and old.st_flags == 0
        and digest(path) == pin,
        "Unexpected source state",
    )
    require(
        shutil.disk_usage(scratch).free > old.st_size + 64 * MIB, "Insufficient staging reserve"
    )
    # Limit the operation to ordinary data forks. ditto natively carries ACLs;
    # pre-existing extended metadata needs a separate comparison.
    if subprocess.check_output(["/usr/bin/xattr", str(path)]).strip():
        return 0
    tag = uuid.uuid4().hex
    stage = scratch / (".replay-compressed-" + tag)
    backup = scratch / (".replay-rollback-" + tag)
    require(not os.path.lexists(stage) and not os.path.lexists(backup), "Staging name occupied")
    try:
        subprocess.run(["/usr/bin/ditto", "--hfsCompression", path, stage], check=True)
        candidate = stage.lstat()
        require(
            candidate.st_nlink == 1
            and candidate.st_dev == old.st_dev
            and metadata(candidate) == metadata(old)
            and acl(stage) == acl(path)
            and digest(stage) == pin,
            "Staged file lost bytes or metadata",
        )
        if candidate.st_flags == 0 and candidate.st_blocks >= old.st_blocks:
            return 0
        require(candidate.st_flags == COMPRESSED, "Missing native transparent-compression flag")
        gain = (old.st_blocks - candidate.st_blocks) * 512
        if gain <= 0:
            return 0
        require(
            original_key(path.lstat()) == original_key(old)
            and path.lstat().st_nlink == 1
            and digest(path) == pin,
            "Source changed before replacement",
        )
        install(path, stage, backup, old, candidate, pin)
        return gain
    finally:
        if os.path.lexists(stage):
            stage.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "canary", "batch", "verify"])
    parser.add_argument(
        "--free-mib", type=int, default=2048, choices=range(512, 4097), metavar="512..4096"
    )
    parser.add_argument("--mim-root", type=Path, required=True, help="reconstructed MIM tree")
    parser.add_argument(
        "--generation-manifest", type=Path, required=True, help="pinned original generation manifest"
    )
    args = parser.parse_args()
    mim_root = args.mim_root.absolute()
    scratch = mim_root / RELATIVE
    pins = inventory(mim_root, args.generation_manifest)
    if args.action == "verify":
        print(json.dumps(verify_all(mim_root, pins), sort_keys=True))
        return
    directory = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = eligible(mim_root, pins)
        before = shutil.disk_usage(scratch).free
        report = {"eligible": len(rows), "free_before": before, "action": args.action}
        if args.action in {"canary", "batch"}:
            processor = subprocess.check_output(
                ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]
            )
            require(processor.strip() == b"Apple M1 Max", "Only the private M1 replay is eligible")
        if args.action == "plan":
            report["allocated_eligible_bytes"] = sum(p.lstat().st_blocks * 512 for _, p, _ in rows)
        elif args.action == "canary":
            path = scratch / CANARY
            pin = pins[str(RELATIVE / CANARY)]
            report.update(savings_bytes=compact(scratch, path, pin), canary_sha256=pin)
            require(report["savings_bytes"] > 0 and digest(path) == pin, "Canary failed")
        else:
            path = scratch / CANARY
            require(
                path.lstat().st_flags == COMPRESSED
                and path.lstat().st_nlink == 1
                and digest(path) == pins[str(RELATIVE / CANARY)],
                "Require installed verified canary",
            )
            count = savings = 0
            for size, path, pin in rows:
                free = shutil.disk_usage(scratch).free
                if free >= args.free_mib * MIB:
                    break
                if size + 64 * MIB >= free:
                    continue
                gained = compact(scratch, path, pin)
                count += int(gained > 0)
                savings += gained
            report.update(compacted=count, savings_bytes=savings)
        report["free_after"] = shutil.disk_usage(scratch).free
        print(json.dumps(report, sort_keys=True))
    finally:
        os.close(directory)


if __name__ == "__main__":
    main()
