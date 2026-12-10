"""Closed current-ledger PRESTART contract, 2026-12-10 (#220/#228/#352).

Inputs are bounded separately pinned operator bytes and caller-reconstructed
package/account/reviewer bindings and ledger state. Outputs are checked data,
never an issuance, quota increase, scientific judgment or native admission.
The Edge consumer supplies filesystem/issuer authentication and holds its
ledger lock across the actual start. A digest alone authenticates no operator.
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

PROFILE = "kg-microbe-current-ledger-prestart/v1-candidate"
MAX_BYTES = 64 * 1024
MAX_LIFETIME_SECONDS = 300
HASH = re.compile(r"[0-9a-f]{64}\Z")
SCHEMA_PATH = Path(__file__).parent.parent / "schema/current_ledger_prestart.json"
SCHEMA_BYTES = SCHEMA_PATH.read_bytes()
SCHEMA = json.loads(SCHEMA_BYTES)
SOURCE_BYTES = Path(__file__).read_bytes()


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _unique(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value, "Duplicate PRESTART key")
        value[key] = item
    return value


def _nonfinite(value):
    raise ValueError("Nonfinite PRESTART value: " + value)


def utc(value):
    require(type(value) is str and value.endswith("Z"), "PRESTART time must use UTC Z")
    result = datetime.fromisoformat(value[:-1] + "+00:00")
    require(result.utcoffset().total_seconds() == 0, "PRESTART time is not UTC")
    return result


def load(raw, expected_sha256):
    """Validate closed shape and exact externally supplied bytes, no self trust."""
    require(type(expected_sha256) is str and HASH.fullmatch(expected_sha256),
            "Expected independent PRESTART digest")
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "Invalid PRESTART size")
    require(digest(raw) == expected_sha256, "PRESTART digest differs")
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_nonfinite)
    try:
        Draft202012Validator(SCHEMA).validate(value)
    except ValidationError as exc:
        raise ValueError("Invalid closed PRESTART contract: " + exc.message) from exc
    # JSON Schema's integer permits 1.0; protocol counters require exact integers.
    counts = [value["ledger"]["event_count"]] + [
        value["own_allowance"][key] for key in (
            "allocated_words", "charged_words", "outstanding_reserved_words", "effective_words",
            "over_budget_debt_words", "public_additional_words", "other_cases_additional_words")]
    require(all(type(item) is int and item >= 0 for item in counts), "Noninteger PRESTART count")
    start, end = utc(value["observed_at"]), utc(value["expires_at"])
    require(0 < (end - start).total_seconds() <= MAX_LIFETIME_SECONDS,
            "PRESTART validity interval exceeds the bounded start window")
    own, binding = value["own_allowance"], value["binding"]
    require(own["account_id"] == binding["account_id"]
            and own["source_sha256"] == binding["source_sha256"]
            and own["case_id"] == binding["case_id"]
            and own["reviewer_id"] == binding["reviewer"]["id"]
            and own["slot"] == binding["reviewer"]["slot"], "PRESTART own identity differs")
    require(own["effective_words"] <= own["outstanding_reserved_words"] <= own["allocated_words"],
            "PRESTART allowance exceeds own reservation")
    return value


def validate(raw, expected_sha256, *, binding, ledger, own_allowance, now=None):
    """Require exact independently reconstructed current state at an actual start.

    A supplied expected binding or own view cannot be taken from the record being
    checked. The caller derives them from its fixed package and locked journal.
    This pure function does not consume a record or guarantee its later currency.
    """
    value = load(raw, expected_sha256)
    require(value["binding"] == binding, "PRESTART package/grant/account/source/session binding differs")
    require(value["ledger"] == ledger, "PRESTART is stale: ledger head/count changed")
    require(value["own_allowance"] == own_allowance, "PRESTART own effective allowance changed")
    clock = datetime.now(timezone.utc) if now is None else now
    require(isinstance(clock, datetime) and clock.tzinfo is not None
            and clock.utcoffset().total_seconds() == 0, "Expected aware UTC start clock")
    require(utc(value["observed_at"]) <= clock < utc(value["expires_at"]),
            "PRESTART is future-dated or expired")
    return deepcopy(value)
