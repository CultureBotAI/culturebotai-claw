"""The supported floor and the required pytest job both exercise the decoder (#1338)."""

import shlex
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/tests.yaml"


@pytest.mark.parametrize(("job_id", "version"), [("python-floor", "3.11"), ("pytest", "3.13")])
def test_ci_collects_default_suite_and_runs_cycle_export(job_id, version):
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    job = jobs[job_id]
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
        # Every part runs the default suite with only a file partition. The
        # required check must fail even if its upstream matrix was skipped.
        assert job.get("name", job_id) == "pytest"
        assert "matrix" not in job.get("strategy", {})
        assert job["needs"] == "pytest-part" and job["if"] == "${{ always() }}"
        assert steps[0]["run"] == 'test "${{ needs.pytest-part.result }}" = success'
        assert "if" not in steps[0] and not steps[0].get("continue-on-error")

        worker = jobs["pytest-part"]
        assert not worker.get("continue-on-error") and "if" not in worker
        assert worker["strategy"]["matrix"] == {"part": [1, 2, 3, 4]}
        assert worker["strategy"]["fail-fast"] is False
        worker_steps = worker["steps"]
        setup = next(s for s in worker_steps if s.get("uses", "").startswith("astral-sh/setup-uv@"))
        assert setup["with"]["python-version"] == version
        (run,) = [s for s in worker_steps if "python -m pytest" in s.get("run", "")]
        assert "if" not in run and not run.get("continue-on-error")
        args = shlex.split(run["run"])
        assert [a for a in args if not a.startswith("--cov")] == [
            *shlex.split("uv run --extra dev python -m pytest -q"),
            "--ci-part=${{ matrix.part }}", "--durations=20",
        ]
        safety = ["cli.main", "plugins.repository_settings", "plugins.lock_manager",
                  "plugins.git_integration", "plugins.just_runner"]
        assert [a for a in args if a.startswith("--cov=")] == [
            "--cov=src", *(f"--cov={m}" for m in safety)
        ]
        coverage = shlex.split("uv run --extra dev coverage")
        (combine,) = [cmd for cmd in commands if cmd[:6] == [*coverage, "combine"]]
        assert combine[6:] == ["$RUNNER_TEMP/parts/pytest-coverage-{1,2,3,4}/coverage-data"]
        assert [*coverage, "report", "--show-missing", "--fail-under=70"] in commands
        include = ",".join(m.replace(".", "/") + ".py" for m in safety)
        assert [*coverage, "report", f"--include={include}", "--fail-under=60"] in commands
