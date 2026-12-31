"""Publish evidence reports without opening any existing destination for writing."""
from __future__ import annotations

import os
import secrets
import stat
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path

from kg_microbe_evidence import EvidenceError
from kg_microbe_governance import _open_parent, _owned_descriptor, _write_staged_file


def _reject_tracked(directory: Path, names: list[str]) -> None:
    """Check both the index and HEAD, including paths absent from the working tree."""
    for root in (directory, *directory.parents):
        if not os.path.lexists(root / ".git"):
            continue
        paths = [f":(literal,icase){(directory / name).relative_to(root)}" for name in names]
        # Don't let a caller's GIT_DIR, index or pathspec settings redirect this check.
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--with-tree=HEAD", "--", *paths],
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            capture_output=True, check=False,
        )
        if result.returncode or result.stdout:
            raise EvidenceError("report destination is tracked or its Git status cannot be verified")


def _check_targets(fd: int, directory: Path, names: list[str], inputs: Iterable[Path]) -> None:
    if not os.path.samestat(os.fstat(fd), directory.stat(follow_symlinks=False)):
        raise EvidenceError("report directory changed")
    _reject_tracked(directory, names)
    existing = set()
    for name in names:
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise EvidenceError("report destination must be a regular file with no links or aliases")
        existing.add((info.st_dev, info.st_ino))
    if existing:
        for path in inputs:
            try:
                source = path.stat()
            except FileNotFoundError:
                continue
            if (source.st_dev, source.st_ino) in existing:
                raise EvidenceError("report destination is an input")


def write_reports(output: Path, stem: str, rendered: Mapping[str, str], *, inputs: Iterable[Path]) -> None:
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
        _check_targets(fd, directory, names, inputs)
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
                os.replace(staged[name], name, src_dir_fd=fd, dst_dir_fd=fd)
                del staged[name]
        finally:
            for temporary in staged.values():
                _remove(fd, temporary)


def _remove(fd: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=fd)
    except FileNotFoundError:
        pass
