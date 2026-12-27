"""Bounded-fetch and retry-status contracts for the standalone checker."""

from __future__ import annotations

import gc
import subprocess
import time
import urllib.error
import weakref
from collections import Counter
from email.message import Message
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from kg_microbe_governance.artifacts.scripts import check_vendored_sync as checker

RAW_URL = (
    "https://raw.githubusercontent.com/CultureBotAI/culturebotai-claw/"
    + "a" * 40
    + "/src/kg_microbe_governance/vendored_artifacts.json"
)


class _Response:
    def __init__(
        self,
        *,
        url: str = RAW_URL,
        headers: dict[str, str] | None = None,
        chunks: tuple[bytes, ...] = (b"payload", b""),
    ) -> None:
        self._url = url
        self.headers = headers or {}
        self._chunks = iter(chunks)

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def geturl(self) -> str:
        return self._url

    def read(self, _size: int) -> bytes:
        return next(self._chunks)


def test_fetch_returns_bytes_from_bounded_chunk_loop(monkeypatch) -> None:
    monkeypatch.setattr(checker.urllib.request, "urlopen", lambda *_a, **_k: _Response())
    assert checker.fetch_url(RAW_URL) == b"payload"


def test_fetch_rejects_redirect_outside_raw_github(monkeypatch) -> None:
    monkeypatch.setattr(
        checker.urllib.request,
        "urlopen",
        lambda *_a, **_k: _Response(url="https://example.invalid/payload"),
    )
    with pytest.raises(checker.CanonicalFetchError, match="redirected outside"):
        checker.fetch_url(RAW_URL)


def test_redirect_diagnostic_never_echoes_userinfo_path_or_query(monkeypatch) -> None:
    secret_url = "https://user:token@example.invalid/private?api_key=secret"
    monkeypatch.setattr(
        checker.urllib.request,
        "urlopen",
        lambda *_a, **_k: _Response(url=secret_url),
    )

    with pytest.raises(checker.CanonicalFetchError) as caught:
        checker.fetch_url(RAW_URL)

    message = str(caught.value)
    assert "https://example.invalid" in message
    assert "user:token" not in message
    assert "/private" not in message
    assert "api_key=secret" not in message


def test_fetch_enforces_total_deadline_between_chunks(monkeypatch) -> None:
    moments = iter((10.0, 10.1, 11.1))
    monkeypatch.setattr(checker.time, "monotonic", lambda: next(moments))
    monkeypatch.setattr(
        checker.urllib.request,
        "urlopen",
        lambda *_a, **_k: _Response(chunks=(b"partial", b"never-read")),
    )
    with pytest.raises(checker.CanonicalFetchError, match="exceeded 1 seconds"):
        checker.fetch_url(RAW_URL, timeout=1)


def test_fetch_failure_uses_retryable_exit_one(monkeypatch, capsys) -> None:
    def unavailable(*_args: Any, **_kwargs: Any) -> tuple[int, tuple[str, ...]]:
        raise checker.CanonicalFetchError("offline fixture")

    monkeypatch.setattr(checker, "check_repository", unavailable)
    assert checker.main(["--root", "/does/not/matter"]) == 1
    assert "FETCH ERROR" in capsys.readouterr().err


def test_local_precondition_failure_remains_exit_two(monkeypatch, capsys) -> None:
    def invalid(*_args: Any, **_kwargs: Any) -> tuple[int, tuple[str, ...]]:
        raise checker.GovernanceError("bad pin fixture")

    monkeypatch.setattr(checker, "check_repository", invalid)
    assert checker.main(["--root", "/does/not/matter"]) == 2
    assert "ERROR: bad pin fixture" in capsys.readouterr().err


def _server_error(status: int, url: str = RAW_URL) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, status, "fixture", Message(), None)


@pytest.fixture
def scripted_server(monkeypatch):
    """Answer requests from a list of results; record each request and each wait."""

    def start(*results: Any) -> tuple[list[str], list[float]]:
        remaining = iter(results)
        requests: list[str] = []
        waits: list[float] = []

        def urlopen(request: Any, **_kwargs: Any) -> _Response:
            requests.append(request.full_url)
            result = next(remaining)
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(checker.urllib.request, "urlopen", urlopen)
        # Replace only the checker's clock. Python's subprocess module also calls
        # time.sleep while a slow git exits, and those are not retry waits (#1528).
        clock = SimpleNamespace(sleep=waits.append, monotonic=time.monotonic)
        monkeypatch.setattr(checker, "time", clock)
        return requests, waits

    return start


@pytest.fixture
def pinned_mech(tmp_path: Path) -> Path:
    """A TraitMech checkout that contains only its canonical pin."""

    root = tmp_path / "TraitMech"
    pin = root / checker.DEFAULT_PIN_PATH
    pin.parent.mkdir(parents=True)
    pin.write_text("a" * 40 + "\n")
    pin.chmod(0o644)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", "https://github.com/CultureBotAI/TraitMech.git"],
        cwd=root,
        check=True,
    )
    return root


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_fetch_retries_a_temporary_server_error(scripted_server, capsys, status) -> None:
    requests, waits = scripted_server(
        _server_error(status), _server_error(status), _Response()
    )

    assert checker.fetch_url(RAW_URL) == b"payload"

    assert requests == [RAW_URL] * 3
    assert waits == [2, 5]
    notes = capsys.readouterr().err.splitlines()
    assert len(notes) == 2
    assert all(f"HTTP {status}" in note and RAW_URL in note for note in notes)


def test_fetch_gives_each_attempt_its_own_deadline(scripted_server, monkeypatch) -> None:
    requests, waits = scripted_server(_server_error(503), _Response())
    # The first attempt starts at 0 s; the second starts long after its deadline.
    moments = iter((0.0, 100.0, 100.1, 100.2))
    monkeypatch.setattr(checker.time, "monotonic", lambda: next(moments))

    assert checker.fetch_url(RAW_URL, timeout=1) == b"payload"
    assert len(requests) == 2
    assert waits == [2]


@pytest.mark.parametrize("status", [400, 403, 404, 408, 429, 501, 505])
def test_fetch_does_not_retry_other_http_errors(scripted_server, status) -> None:
    requests, waits = scripted_server(_server_error(status))

    with pytest.raises(checker.CanonicalFetchError, match=f"HTTP Error {status}"):
        checker.fetch_url(RAW_URL)

    assert len(requests) == 1
    assert waits == []


@pytest.mark.parametrize(
    "result",
    [
        urllib.error.URLError("no route to host"),
        TimeoutError("timed out"),
        _Response(url="https://example.invalid/payload"),
        _server_error(503, url="https://example.invalid/payload"),
        _Response(headers={"Content-Length": str(checker.MAX_DOWNLOAD_BYTES + 1)}),
    ],
    ids=["network", "timeout", "redirect", "redirect-then-503", "oversized"],
)
def test_fetch_does_not_retry_other_failures(scripted_server, result) -> None:
    requests, waits = scripted_server(result)

    with pytest.raises(checker.CanonicalFetchError):
        checker.fetch_url(RAW_URL)

    assert len(requests) == 1
    assert waits == []


def test_fetch_releases_the_failed_response_before_waiting(monkeypatch) -> None:
    failed: list[weakref.ref[urllib.error.HTTPError]] = []
    held_while_waiting: list[bool] = []

    def urlopen(*_args: Any, **_kwargs: Any) -> _Response:
        if len(failed) == 2:
            return _Response()
        try:
            raise _server_error(503)
        except urllib.error.HTTPError as exc:
            failed.append(weakref.ref(exc))
            raise

    monkeypatch.setattr(checker.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(
        checker.time,
        "sleep",
        lambda _delay: held_while_waiting.append(failed[-1]() is not None),
    )
    # Without the collector, only reference counting can release the response.
    gc.disable()
    try:
        assert checker.fetch_url(RAW_URL) == b"payload"
    finally:
        gc.enable()

    assert held_while_waiting == [False, False]


def test_check_stops_with_exit_one_after_three_server_errors(
    scripted_server, pinned_mech, capsys
) -> None:
    requests, waits = scripted_server(*[_server_error(503)] * 3)

    assert checker.main(["--root", str(pinned_mech), "--repository", "traitmech"]) == 1

    assert len(requests) == 3
    assert waits == [2, 5]
    last_line = capsys.readouterr().err.splitlines()[-1]
    assert last_line.startswith("FETCH ERROR: ")
    assert "HTTP Error 503" in last_line


def test_check_downloads_a_file_with_a_wrong_checksum_only_once(
    monkeypatch, pinned_mech, capsys
) -> None:
    changed = "src/kg_microbe_governance/artifacts/scripts/check_vendored_sync.py"
    package = files("kg_microbe_governance")
    requests: Counter[str] = Counter()

    def urlopen(request: Any, **_kwargs: Any) -> _Response:
        path = request.full_url.split("a" * 40 + "/", 1)[1]
        requests[path] += 1
        content = package.joinpath(
            path.removeprefix("src/kg_microbe_governance/")
        ).read_bytes()
        if path == changed:
            content += b"# changed\n"
        return _Response(url=request.full_url, chunks=(content, b""))

    monkeypatch.setattr(checker.urllib.request, "urlopen", urlopen)

    assert checker.main(["--root", str(pinned_mech), "--repository", "traitmech"]) == 1

    assert f"CANONICAL ERROR: {changed} checksum differs" in capsys.readouterr().err
    assert requests[changed] == 1
    assert set(requests.values()) == {1}
