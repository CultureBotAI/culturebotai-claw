"""Anonymous GitHub quota handling with synthetic HTTP responses and a fake clock."""

import io
import json
import socket
import urllib.error
from email.message import Message
from http.client import IncompleteRead
from pathlib import Path

import pytest

from kg_microbe_governance import automatic_fleet_component as component
from kg_microbe_governance import automatic_private_audit_cli as cli
from kg_microbe_governance import private_scaleup_audit as manual
from kg_microbe_governance import public_repository_metadata as metadata

PUBLIC = "CultureBotAI/PublicMech"
OTHER = "CultureBotAI/OtherMech"
NOW = 1_800_000_000
HINT = "reason=anonymous_quota_exhausted action=rerun_after_reset"
REMAINING = "X-RateLimit-Remaining"
RESET = "X-RateLimit-Reset"
SECRET = "do-not-log-this"


class Clock:
    wall = float(NOW)
    elapsed = 0.0

    def __init__(self):
        self.waits = []

    def time(self):
        return self.wall

    def monotonic(self):
        return self.elapsed

    def sleep(self, seconds):
        assert 0 < seconds <= 300
        self.waits.append(seconds)
        self.wall += seconds
        self.elapsed += seconds


@pytest.fixture
def clock(monkeypatch):
    def refuse(*args, **kwargs):
        pytest.fail("Live network is forbidden")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    clock = Clock()
    monkeypatch.setattr(metadata, "time", clock)
    return clock


class Response(io.BytesIO):
    def __init__(self, body, status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}


def valid(repository=PUBLIC):
    body = {"full_name": repository, "private": False, "default_branch": "main"}
    raw = json.dumps(body).encode()
    return Response(raw, headers={"Content-Length": str(len(raw))})


def limited(offset=4, status=403, **extra):
    headers = {REMAINING: "0", RESET: str(NOW + offset), "X-RateLimit-Limit": "60", **extra}
    return urllib.error.HTTPError(SECRET, status, SECRET, headers, io.BytesIO(SECRET.encode()))


def transport(monkeypatch, *replies):
    responses = iter(replies)
    calls = []

    class Opener:
        def open(self, request, timeout):
            assert request.get_method() == "GET" and timeout == 30
            assert not request.has_header("Authorization")
            calls.append(request.full_url)
            response = next(responses)
            if isinstance(response, Exception):
                raise response
            return response

    def build(handler):
        assert isinstance(handler, manual.NoRedirect)
        return Opener()

    monkeypatch.setenv("GH_PUBLIC_READ_TOKEN", SECRET)
    monkeypatch.setattr(metadata.urllib.request, "build_opener", build)
    return calls


@pytest.mark.parametrize("status", [403, 429])
def test_retries_same_anonymous_request_only_after_reset(clock, monkeypatch, status):
    clock.wall += 0.25
    error = limited(status=status)
    calls = transport(monkeypatch, error, valid())
    client = metadata.PublicRepositoryMetadata([PUBLIC])
    assert client.get(PUBLIC)["full_name"] == PUBLIC
    assert calls == ["https://api.github.com/repos/" + PUBLIC] * 2
    assert clock.waits == [4.75]
    assert error.closed


@pytest.mark.parametrize("retry_after,expected", [("2", 5), ("9", 9)])
def test_response_status_honors_both_reset_and_retry_after(
    clock, monkeypatch, retry_after, expected,
):
    headers = {REMAINING.lower(): "0", RESET.lower(): str(NOW + 4), "Retry-After": retry_after}
    refused = Response(b"", 429, headers)
    transport(monkeypatch, refused, valid())
    assert metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)["private"] is False
    assert clock.waits == [expected] and refused.closed


@pytest.mark.parametrize("offset", [0, -1, 300, 86_400])
def test_stale_or_out_of_window_reset_fails_immediately(clock, monkeypatch, offset):
    calls = transport(monkeypatch, limited(offset))
    with pytest.raises(metadata.PublicMetadataFailure) as caught:
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    assert HINT in metadata.diagnostic_suffix(caught.value)
    assert not clock.waits and len(calls) == 1


@pytest.mark.parametrize("reset", [None, "-1", "1.2", "٠", "4294967296", SECRET])
def test_missing_or_untrusted_reset_never_schedules_a_retry(clock, monkeypatch, reset):
    error = limited()
    if reset is None:
        del error.headers[RESET]
    else:
        error.headers[RESET] = reset
    calls = transport(monkeypatch, error)
    with pytest.raises(metadata.PublicMetadataFailure) as caught:
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    message = metadata.diagnostic_suffix(caught.value)
    assert HINT in message and "rate_reset=" not in message and SECRET not in message
    assert not clock.waits and len(calls) == 1


@pytest.mark.parametrize("name", [RESET, REMAINING])
def test_ambiguous_headers_never_authorize_sleep(clock, monkeypatch, name):
    headers = Message()
    headers[REMAINING] = "0"
    headers[RESET] = str(NOW + 4)
    headers[name.lower()] = "1"
    calls = transport(monkeypatch, urllib.error.HTTPError(SECRET, 403, SECRET, headers, None))
    with pytest.raises(metadata.PublicMetadataFailure):
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    assert not clock.waits and len(calls) == 1


@pytest.mark.parametrize("status,remaining", [(403, "1"), (429, "bad"), (302, "0"), (503, "0")])
def test_no_retry_or_quota_claim_without_positive_evidence(clock, monkeypatch, status, remaining):
    calls = transport(monkeypatch, limited(status=status, **{REMAINING: remaining}))
    with pytest.raises(metadata.PublicMetadataFailure) as caught:
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    assert HINT not in metadata.diagnostic_suffix(caught.value)
    assert not clock.waits and len(calls) == 1


@pytest.mark.parametrize("retry_after", ["301", "bad"])
def test_cannot_ignore_a_conflicting_retry_after(clock, monkeypatch, retry_after):
    calls = transport(monkeypatch, limited(**{"Retry-After": retry_after}))
    with pytest.raises(metadata.PublicMetadataFailure):
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    assert not clock.waits and len(calls) == 1


def test_deadline_is_monotonic_and_shared_across_repositories(clock, monkeypatch):
    calls = transport(monkeypatch, limited(209), valid(), limited(250))
    client = metadata.PublicRepositoryMetadata([PUBLIC, OTHER])
    assert client.get(PUBLIC)["full_name"] == PUBLIC
    clock.elapsed += 60  # Time spent cloning. The wall clock has not advanced with it.
    with pytest.raises(metadata.PublicMetadataFailure):
        client.get(OTHER)
    assert len(calls) == 3 and clock.waits == [210]


@pytest.mark.parametrize("jump", ["wall-back", "oversleep", "early-wake"])
def test_recheck_both_clocks_before_retry(clock, monkeypatch, jump):
    sleep = clock.sleep

    def jump_during_sleep(seconds):
        sleep(seconds)
        if jump == "wall-back":
            clock.wall -= 10
        elif jump == "early-wake":
            clock.elapsed -= 1
        else:
            clock.elapsed += 300

    clock.sleep = jump_during_sleep
    calls = transport(monkeypatch, limited())
    with pytest.raises(metadata.PublicMetadataFailure):
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    assert clock.waits == [5] and len(calls) == 1


@pytest.mark.parametrize("failure", ["partial", "invalid", "mismatch", "timeout", "interrupted"])
def test_retry_must_still_obtain_complete_verified_metadata(clock, monkeypatch, failure):
    response = valid()
    if failure == "partial":
        response.headers = {"Content-Length": str(len(response.getvalue()) + 1)}
    elif failure == "invalid":
        response = Response(b'{"full_name":')
    elif failure == "mismatch":
        response = valid(OTHER)
    elif failure == "interrupted":
        response = IncompleteRead(SECRET.encode())
    else:
        response = TimeoutError(SECRET)
    calls = transport(monkeypatch, limited(), response)
    with pytest.raises(metadata.PublicMetadataFailure) as caught:
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    assert HINT not in metadata.diagnostic_suffix(caught.value)
    assert len(calls) == 2 and clock.waits == [5]


def test_two_retries_across_fleet_then_exit_two_without_partial_receipt(
    clock, monkeypatch, tmp_path, capsys,
):
    model = component.parse_manifest(
        (Path(__file__).parents[1] / component.auto.MANIFEST_PATH).read_bytes()
    )
    first, second = [model.consumers[key].github for key in sorted(model.consumers)[:2]]
    calls = transport(monkeypatch, limited(4), valid(first), limited(9), limited(14))
    sha = "a" * 40
    clones = []
    monkeypatch.setattr(cli, "integer", lambda name: 1)
    monkeypatch.setattr(cli, "protected_runtime", lambda *args: sha)
    monkeypatch.setattr(manual, "GitHubRead", lambda token: object())
    monkeypatch.setattr(component.auto, "parent_binding", lambda *a, **k: {"protected_main_sha": sha})
    monkeypatch.setattr(component, "git", lambda root, *args: clones.append(args) or "")

    def audit(public, trusted, binding, workspace):
        return component.clone_public(public, workspace, {"protected": model, "candidate": model})

    monkeypatch.setattr(component, "public_component", audit)
    receipt = tmp_path / "receipt.json"
    code = component.main([
        "--trusted-root", str(tmp_path), "--workspace", str(tmp_path / "workspace"),
        "--output", str(receipt), "--checkout-sha", sha,
    ])
    captured = capsys.readouterr()
    assert code == 2 and not receipt.exists() and captured.out == ""
    assert "stage=public_metadata code=transport_refused" in captured.err
    assert HINT in captured.err and SECRET not in captured.err
    assert "rate_reset=1800000014" in captured.err
    assert clock.waits == [5, 5]
    assert calls == ["https://api.github.com/repos/" + r for r in (first, first, second, second)]
    assert [args[-2] for args in clones if args[0] == "clone"] == [f"https://github.com/{first}.git"]


def test_second_retry_can_recover_inside_the_shared_window(clock, monkeypatch):
    calls = transport(monkeypatch, limited(2), limited(298, status=429), valid())
    assert metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)["full_name"] == PUBLIC
    assert len(calls) == 3 and clock.waits == [3, 296]


def test_quota_hint_never_discloses_reserved_identity(clock, monkeypatch):
    model = component.parse_manifest(
        (Path(__file__).parents[1] / component.auto.MANIFEST_PATH).read_bytes()
    )
    transport(monkeypatch, limited(600))
    client = metadata.PublicRepositoryMetadata([manual.PRIVATE], reviewed_manifest=model)
    with pytest.raises(metadata.PublicMetadataFailure) as caught:
        client.get(manual.PRIVATE)
    assert metadata.diagnostic_suffix(caught.value).strip() == HINT
    assert not clock.waits


def test_short_response_cannot_pass_even_if_prefix_is_valid_json(clock, monkeypatch):
    response = valid()
    response.headers = {"Content-Length": str(len(response.getvalue()) + 10)}
    calls = transport(monkeypatch, response)
    with pytest.raises(metadata.PublicMetadataFailure):
        metadata.PublicRepositoryMetadata([PUBLIC]).get(PUBLIC)
    assert len(calls) == 1 and not clock.waits
