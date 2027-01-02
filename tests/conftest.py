"""Test project source, even when a timestamp-valid bytecode cache exists.

A same-size mutation with the same integer mtime can otherwise execute old code
(#380). Disabling bytecode writes alone does not disable reading existing pycs.
This hook covers normal imports and explicit spec/exec_module loaders, including
scripts imported by another script. Dependency caches remain untouched.
"""
from __future__ import annotations

from bisect import bisect_right
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOTS = tuple(ROOT / name for name in ("scripts", "src", "cli", "plugins", "pipelines"))


# Whole-file ranges, balanced using the timings from the main CI suite.
# New files always belong to exactly one part. Local runs collect as usual.
_CI_BOUNDARIES = ("test_governance_", "test_governance_fetch", "test_lock_manager")


def pytest_addoption(parser):
    parser.addoption(
        "--ci-part", type=int, choices=range(1, len(_CI_BOUNDARIES) + 2),
        help="Run one file range of the GitHub Actions test matrix.",
    )


def pytest_ignore_collect(collection_path, config):
    part = config.getoption("ci_part")
    if part is not None and collection_path.match("test_*.py") and collection_path.is_file():
        if bisect_right(_CI_BOUNDARIES, collection_path.name) + 1 != part:
            return True
    return None


def pytest_configure(config):
    original = SourceFileLoader.get_code
    patch = pytest.MonkeyPatch()

    def source_code(loader, fullname):
        filename = loader.get_filename(fullname)
        path = Path(filename).resolve()
        if any(path.is_relative_to(root) for root in SOURCE_ROOTS):
            return loader.source_to_code(loader.get_data(filename), filename)
        return original(loader, fullname)

    patch.setattr(SourceFileLoader, "get_code", source_code)
    config.add_cleanup(patch.undo)
