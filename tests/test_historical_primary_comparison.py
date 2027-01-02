"""Reject substituted approvals and mutually consistent foreign operators in Claw #1401."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/adhoc"))
from compare_historical_primary_generations import (  # noqa: E402
    APPROVED_ROW_SHA,
    MIXED_INDEX_SHA,
    OPERATOR,
    REVIEW_SOURCE,
    verify_approval_scope,
)


@pytest.mark.parametrize(
    "change", ["common-operator", "control", "trial", "review-source", "index", *APPROVED_ROW_SHA]
)
def test_whole_comparison_requires_the_committed_approvals(change):
    """Hold every other authority fixed, including both operators in the common-substitution case."""
    rows = dict(APPROVED_ROW_SHA)
    verify_approval_scope(OPERATOR, OPERATOR, REVIEW_SOURCE, MIXED_INDEX_SHA, rows)
    if change in rows:
        rows[change] = "0" * 64
    with pytest.raises(ValueError, match="approved result differs"):
        verify_approval_scope(
            "a" * 40 if change in {"control", "common-operator"} else OPERATOR,
            "a" * 40 if change in {"trial", "common-operator"} else OPERATOR,
            "b" * 40 if change == "review-source" else REVIEW_SOURCE,
            "e" * 64 if change == "index" else MIXED_INDEX_SHA,
            rows,
        )
