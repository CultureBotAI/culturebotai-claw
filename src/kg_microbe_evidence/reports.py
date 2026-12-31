"""Publish evidence reports without opening any existing destination for writing."""
from __future__ import annotations

import os
import secrets
import stat
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path

from kg_microbe_evidence import EvidenceError, FileId, file_id
from kg_microbe_governance import _open_parent, _owned_descriptor, _write_staged_file


def _tracked_files(fd: int, directory: Path, names: list[str]) -> set[FileId]:
    """Check the index and HEAD in the actual output directory, including deleted files."""
    identities: set[FileId] = set()
    parent_id = file_id(os.fstat(fd))
    for root in (directory, *directory.parents):
        if not os.path.lexists(root / ".git"):
            continue
        # Git's icase pathspec and the filesystem can disagree in either direction.
        # Ask Git for the indexed spellings, then let the filesystem resolve them.
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--with-tree=HEAD"],
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            capture_output=True, check=False,
        )
        if result.returncode:
            raise EvidenceError("report Git status cannot be verified")
        parents: dict[str, bool] = {}
        for relative in result.stdout.split(b"\0"):
            if not relative:
                continue
            parent, leaf = os.path.split(os.fsdecode(relative))
            if parent not in parents:
                try:
                    parents[parent] = file_id((root / parent).stat()) == parent_id
                except (FileNotFoundError, NotADirectoryError):
                    parents[parent] = False
            if not parents[parent]:
                continue
            try:
                identities.add(file_id(os.stat(leaf, dir_fd=fd, follow_symlinks=False)))
            except FileNotFoundError:
                # No inode for a deleted file. Reserve its indexed name in this directory.
                if any(leaf.casefold() == name.casefold() for name in names):
                    raise EvidenceError("report destination is tracked") from None
    return identities


def _check_targets(fd: int, directory: Path, names: list[str], inputs: tuple[Path, ...],
                   opened: frozenset[FileId]) -> dict[str, FileId]:
    tracked = _tracked_files(fd, directory, names)
    current = set()
    for path in inputs:
        try:
            current.add(file_id(path.stat()))
        except FileNotFoundError:
            continue
    # Do slow Git and input lookups first. Inspect the next destination last,
    # through the same directory handle that will be used for the rename.
    if not os.path.samestat(os.fstat(fd), directory.stat(follow_symlinks=False)):
        raise EvidenceError("report directory changed")
    targets = {}
    for name in reversed(names):
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise EvidenceError("report destination must be a regular file with no links or aliases")
        identity = file_id(info)
        if identity in tracked:
            raise EvidenceError("report destination is tracked")
        if identity in opened or identity in current:
            raise EvidenceError("report destination is an input")
        targets[name] = identity
    return targets


def write_reports(output: Path, stem: str, rendered: Mapping[str, str], *,
                  inputs: Iterable[Path], opened: Iterable[FileId] = ()) -> None:
    """Check every name before publication. Replace each file atomically in the pinned directory."""
    directory = output.expanduser().absolute()
    names = [f"{stem}.{suffix}" for suffix in rendered]
    if (not names or ".." in directory.parts or any(part.casefold() == ".git" for part in directory.parts)
            or any(Path(name).name != name for name in names)):
        raise EvidenceError("invalid report destination")
    # Walk each component without following links. Keep the descriptor for both
    # staging and rename, so replacing an ancestor cannot redirect publication.
    anchor = Path(directory.anchor)
    fd, _ = _open_parent(anchor, str(directory.relative_to(anchor) / names[0]))
    with _owned_descriptor(fd, "report directory"):
        paths, protected = tuple(inputs), frozenset(opened)
        expected = _check_targets(fd, directory, names, paths, protected)
        staged: dict[str, str] = {}
        try:
            for name, text in zip(names, rendered.values(), strict=True):
                temporary = f".report-{secrets.token_hex(16)}"
                try:
                    _write_staged_file(fd, temporary, text.encode("utf-8"), 0o600)
                except FileExistsError:
                    raise EvidenceError("report staging name already exists") from None
                except BaseException:
                    _remove(fd, temporary)
                    raise
                staged[name] = temporary
            for name in names:
                # Recheck all remaining names after staging and before each replacement.
                if _check_targets(fd, directory, list(staged), paths, protected) != expected:
                    raise EvidenceError("report destination changed")
                os.replace(staged[name], name, src_dir_fd=fd, dst_dir_fd=fd)
                expected.pop(name, None)
                del staged[name]
        finally:
            for temporary in staged.values():
                _remove(fd, temporary)


def _remove(fd: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=fd)
    except FileNotFoundError:
        pass
