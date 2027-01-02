"""The supported floor and the required pytest job both exercise the decoder (#1338)."""

import shlex
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/tests.yaml"


@pytest.mark.parametrize(("job_id", "version"), [("python-floor", "3.11"), ("pytest", "3.13")])
def test_ci_collects_default_suite_and_runs_cycle_export(job_id, version):
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"][job_id]
    steps = job["steps"]
    setup = next(step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@"))
    assert setup["with"]["python-version"] == version
    assert not job.get("continue-on-error")
    commands = [
        shlex.split(step["run"]) for step in steps
        if "run" in step and not step.get("continue-on-error") and "if" not in step
    ]
    if version == "3.11":
        checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout@"))
        assert "fetch-depth" not in checkout.get("with", {})
        pytest_cmd = shlex.split("uv run --locked --python 3.11 --extra dev python -m pytest")
        assert [*pytest_cmd, "-qq", "--collect-only"] in commands
        assert [*pytest_cmd, "-q", "tests/test_cycle_status_export.py"] in commands
    else:
        # The required check must keep its name and run the entire default suite.
        assert job.get("name", job_id) == "pytest"
        assert "matrix" not in job.get("strategy", {})
        full_suite = shlex.split("uv run --extra dev python -m pytest -q")
        assert any([arg for arg in cmd if not arg.startswith("--cov")] == full_suite
                   for cmd in commands)
