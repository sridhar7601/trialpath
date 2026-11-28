"""The polite HTTP client: User-Agent, request spacing, retries, and whole-file downloads."""

from __future__ import annotations

import gzip
from pathlib import Path

import httpx
import pytest

from pipeline.config import Settings
from pipeline.http import MAX_ATTEMPTS, MIN_INTERVAL_SECONDS, PoliteClient, user_agent

URL = "https://example.test/data"


class Recorder:
    """Answers each request with the next status in ``statuses`` (the last one repeats)."""

    def __init__(self, *statuses: int, body: bytes = b"{}") -> None:
        self.statuses = list(statuses)
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        index = min(len(self.requests), len(self.statuses)) - 1
        # A streamed body, like a real server's: a download reads it as it arrives.
        return httpx.Response(self.statuses[index], stream=httpx.ByteStream(self.body))


def make_client(settings: Settings, handler: Recorder, sleeps: list[float]) -> PoliteClient:
    return PoliteClient(settings, transport=httpx.MockTransport(handler), sleep=sleeps.append)


def test_user_agent_names_the_project_and_its_repo(settings: Settings) -> None:
    assert user_agent(settings).startswith("trialpath/")
    assert user_agent(settings).endswith("(+https://github.com/sridhar7601/trialpath)")


def test_user_agent_without_a_repo_url_is_just_the_project(settings: Settings) -> None:
    without_url = settings.model_copy(update={"repo_url": None})

    assert "+" not in user_agent(without_url)


def test_user_agent_carries_another_repo_url_when_set(settings: Settings) -> None:
    with_url = settings.model_copy(update={"repo_url": "https://example.test/repo"})

    assert user_agent(with_url).endswith("(+https://example.test/repo)")


def test_requests_send_the_user_agent(settings: Settings) -> None:
    handler = Recorder(200)
    with make_client(settings, handler, []) as client:
        client.get(URL, {"a": "b"})

    assert handler.requests[0].headers["User-Agent"] == user_agent(settings)
    assert handler.requests[0].url.params["a"] == "b"


def test_a_server_fault_is_retried_after_a_wait(settings: Settings) -> None:
    handler = Recorder(503, 429, 200)
    sleeps: list[float] = []
    with make_client(settings, handler, sleeps) as client:
        response = client.get(URL)

    assert response.status_code == 200
    assert len(handler.requests) == 3
    assert len([wait for wait in sleeps if wait >= 1]) == 2  # one backoff wait per retry


def test_a_dropped_connection_is_retried(settings: Settings) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, content=b"{}")

    with PoliteClient(
        settings, transport=httpx.MockTransport(handler), sleep=lambda _: None
    ) as client:
        assert client.get(URL).status_code == 200
    assert calls == 2


def test_a_client_error_is_not_retried(settings: Settings) -> None:
    handler = Recorder(404)
    with make_client(settings, handler, []) as client, pytest.raises(httpx.HTTPStatusError):
        client.get(URL)

    assert len(handler.requests) == 1


def test_a_lasting_fault_gives_up_after_the_last_attempt(settings: Settings) -> None:
    handler = Recorder(503)
    with make_client(settings, handler, []) as client, pytest.raises(httpx.HTTPStatusError):
        client.get(URL)

    assert len(handler.requests) == MAX_ATTEMPTS


def test_requests_are_spaced_out(settings: Settings) -> None:
    now = 100.0
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        nonlocal now
        sleeps.append(seconds)
        now += seconds

    handler = Recorder(200)
    with PoliteClient(
        settings, transport=httpx.MockTransport(handler), sleep=sleep, clock=lambda: now
    ) as client:
        for _ in range(3):
            client.get(URL)

    # The first request goes out at once; each later one waits for its turn.
    assert sleeps == pytest.approx([MIN_INTERVAL_SECONDS, MIN_INTERVAL_SECONDS])


def test_download_writes_the_whole_file(settings: Settings, tmp_path: Path) -> None:
    handler = Recorder(503, 200, body=b"file contents")
    dest = tmp_path / "nested" / "file.bin"
    with make_client(settings, handler, []) as client:
        client.download(URL, dest)

    assert dest.read_bytes() == b"file contents"
    assert list(dest.parent.iterdir()) == [dest]


def test_download_keeps_a_compressed_file_compressed(settings: Settings, tmp_path: Path) -> None:
    packed = gzip.compress(b"<xml/>")

    def handler(request: httpx.Request) -> httpx.Response:
        # NLM serves its .gz files like this; the file on disk must still be the .gz.
        return httpx.Response(
            200, stream=httpx.ByteStream(packed), headers={"Content-Encoding": "x-gzip"}
        )

    dest = tmp_path / "file.gz"
    with PoliteClient(settings, transport=httpx.MockTransport(handler)) as client:
        client.download(URL, dest)

    assert dest.read_bytes() == packed


def test_a_failed_download_leaves_no_file(settings: Settings, tmp_path: Path) -> None:
    handler = Recorder(404)
    dest = tmp_path / "file.bin"
    with make_client(settings, handler, []) as client, pytest.raises(httpx.HTTPStatusError):
        client.download(URL, dest)

    assert not dest.exists()
