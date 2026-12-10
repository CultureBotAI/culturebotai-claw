"""Offline closed PRESTART contract contrasts, 2026-12-10 (#220/#228/#352).

Synthetic bindings only; no operator authentication, ledger I/O or admission is
claimed by these pure contract tests. Edge tests exercise the consuming lock.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from kg_microbe_governance.artifacts.scripts import current_ledger_prestart as prestart


@pytest.fixture
def record():
    sha = "a" * 64
    own = {"account_id": "synthetic", "policy_sha256": sha, "reviewer_id": "own-a",
           "source_sha256": sha, "case_id": "case", "slot": "a", "allocated_words": 4,
           "charged_words": 4, "outstanding_reserved_words": 0, "effective_words": 0,
           "over_budget_debt_words": 0, "attribution": "Synthetic attribution",
           "public_additional_words": 0, "other_cases_additional_words": 0}
    binding = {"package": {"path": "package.json", "sha256": sha},
               "grant": {"path": "grant.json", "sha256": sha},
               "selector": {"path": "selector.json", "sha256": sha},
               "account_id": "synthetic", "account_seed_sha256": sha,
               "source_sha256": sha, "case_id": "case", "occurrence_id": "occurrence",
               "packet_sha256": sha, "source_head": "a" * 40,
               "reviewer": {"id": "own-a", "slot": "a", "root": "/synthetic/a",
                            "session_root": "/synthetic/a/session", "output_root": "/synthetic/a/session/native"},
               "operator": {"root": "/synthetic/operator", "journal": ".temp/account",
                            "native_thread_id": "00000000-0000-0000-0000-000000000001"},
               "implementations": {name: sha for name in ("account", "consumer", "contract", "schema", "lock")}}
    return {"schema": prestart.PROFILE, "issue_id": "a" * 32, "binding": binding,
            "ledger": {"head_sha256": sha, "event_count": 1}, "own_allowance": own,
            "observed_at": "2026-12-10T10:00:00Z", "expires_at": "2026-12-10T10:05:00Z"}


def raw(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode()


def checked(value, expected=None, now=None):
    expected = value if expected is None else expected
    body = raw(value)
    return prestart.validate(body, prestart.digest(body), binding=expected["binding"],
        ledger=expected["ledger"], own_allowance=expected["own_allowance"],
        now=prestart.utc("2026-12-10T10:00:01Z") if now is None else now)


def test_zero_own_capacity_is_valid_control_but_not_proof(record):
    assert checked(record) == record
    assert record["own_allowance"]["effective_words"] == 0
    copied = checked(record)
    copied["own_allowance"]["effective_words"] = 4
    assert record["own_allowance"]["effective_words"] == 0


@pytest.mark.parametrize("field", ["package", "grant", "selector", "account_id", "account_seed_sha256",
                                   "source_sha256", "case_id", "occurrence_id", "packet_sha256",
                                   "reviewer", "operator", "source_head", "implementations"])
def test_foreign_binding_cannot_be_self_authorized(record, field):
    expected = copy.deepcopy(record)
    expected["binding"][field] = {"foreign": True}
    with pytest.raises(ValueError, match="binding differs"):
        checked(record, expected)


@pytest.mark.parametrize("field", ["head_sha256", "event_count"])
def test_stale_head_or_count_refused(record, field):
    expected = copy.deepcopy(record)
    expected["ledger"][field] = "b" * 64 if field == "head_sha256" else 2
    with pytest.raises(ValueError, match="stale"):
        checked(record, expected)


def test_other_current_allowance_refused(record):
    expected = copy.deepcopy(record)
    expected["own_allowance"]["effective_words"] = 1
    with pytest.raises(ValueError, match="allowance changed"):
        checked(record, expected)


@pytest.mark.parametrize("seconds", [-1, 300, 301])
def test_future_or_expired_record_refused(record, seconds):
    now = prestart.utc(record["observed_at"]) + timedelta(seconds=seconds)
    with pytest.raises(ValueError, match="future-dated or expired"):
        checked(record, now=now)


@pytest.mark.parametrize("timestamp", ["2026-12-10T10:05:01Z", "2026-12-10T10:00:00Z",
                                      "2026-12-10T10:05:00+00:00", "2026-13-10T10:05:00Z"])
def test_invalid_or_excessive_window_refused(record, timestamp):
    record["expires_at"] = timestamp
    with pytest.raises(ValueError):
        checked(record)


@pytest.mark.parametrize("value", [True, 1.0, -1])
def test_noninteger_or_negative_count_refused(record, value):
    record["ledger"]["event_count"] = value
    with pytest.raises(ValueError):
        checked(record)


@pytest.mark.parametrize("where", ["record", "binding", "ledger", "own_allowance"])
def test_peer_or_extra_fields_rejected(record, where):
    target = record if where == "record" else record[where]
    target["peer_text"] = "forbidden synthetic peer observation"
    with pytest.raises(ValueError, match="closed"):
        checked(record)


def test_duplicate_nonfinite_and_wrong_external_digest_refused(record):
    body = raw(record)
    with pytest.raises(ValueError, match="digest differs"):
        prestart.load(body, "0" * 64)
    duplicate = body[:-1] + b',"schema":"duplicate"}'
    with pytest.raises(ValueError, match="Duplicate"):
        prestart.load(duplicate, prestart.digest(duplicate))
    nonfinite = body.replace(b'"event_count": 1', b'"event_count": NaN')
    with pytest.raises(ValueError, match="Nonfinite"):
        prestart.load(nonfinite, prestart.digest(nonfinite))


def test_naive_start_clock_refused(record):
    with pytest.raises(ValueError, match="aware UTC"):
        checked(record, now=datetime(2026, 12, 10, 10, 0, 1))
    assert checked(record, now=datetime(2026, 12, 10, 10, 0, 1, tzinfo=timezone.utc)) == record
