"""Exercise the shipped ES module with the fleet's offline test suite."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_shared_map_viewer():
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node is required to test the shared map viewer")
    subprocess.run([node, "--test", str(Path(__file__).with_name("map_viewer.test.mjs"))], check=True)
