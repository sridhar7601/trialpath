"""Polite HTTP for the data downloads: timeouts, a request-rate cap and retries with backoff."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import TracebackType
from typing import Self

import httpx
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from pipeline.config import Settings

# Answers that are worth asking for again: timeouts, rate limits and server-side faults.
RETRY_STATUS = frozenset({408, 429, 500, 502, 503, 504})

# At most 5 requests per second.
MIN_INTERVAL_SECONDS = 0.2
MAX_ATTEMPTS = 5
TIMEOUT = httpx.Timeout(60.0, connect=10.0)


def user_agent(settings: Settings) -> str:
    """Name this project to the data providers, with the repo URL when one is set."""
    try:
        release = version("trialpath")
    except PackageNotFoundError:
        release = "dev"
    agent = f"trialpath/{release}"
    return f"{agent} (+{settings.repo_url})" if settings.repo_url else agent


def _is_retryable(error: BaseException) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in RETRY_STATUS
    return isinstance(error, httpx.TransportError)


class PoliteClient:
    """An ``httpx`` client that spaces its requests out and retries the ones that may recover.

    ``transport``, ``sleep`` and ``clock`` exist so tests can run without a network or a wait.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = httpx.Client(
            headers={"User-Agent": user_agent(settings)},
            timeout=TIMEOUT,
            transport=transport,
        )
        self._sleep = sleep
        self._clock = clock
        self._next_request_at = 0.0
        self._retrying = Retrying(
            stop=stop_after_attempt(MAX_ATTEMPTS),
            wait=wait_exponential_jitter(initial=1, max=30),
            retry=retry_if_exception(_is_retryable),
            sleep=sleep,
            reraise=True,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def get(self, url: str, params: Mapping[str, str | int] | None = None) -> httpx.Response:
        """GET ``url``. Raises ``httpx.HTTPStatusError`` for any answer that is not a success."""
        return self._retrying(self._get_once, url, params)

    def download(self, url: str, dest: Path) -> None:
        """Stream ``url`` into ``dest``, byte for byte as the server sends it.

        Nothing is unpacked on the way: NLM serves its ``.gz`` files with a gzip
        ``Content-Encoding``, and the file on disk has to stay a ``.gz``. The file only
        appears once the download is complete.
        """
        self._retrying(self._download_once, url, dest)

    def _wait_for_turn(self) -> None:
        wait = self._next_request_at - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._next_request_at = max(self._clock(), self._next_request_at) + MIN_INTERVAL_SECONDS

    def _get_once(self, url: str, params: Mapping[str, str | int] | None) -> httpx.Response:
        self._wait_for_turn()
        response = self._client.get(url, params=params)
        response.raise_for_status()
        return response

    def _download_once(self, url: str, dest: Path) -> None:
        self._wait_for_turn()
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        with self._client.stream("GET", url) as response:
            response.raise_for_status()
            with part.open("wb") as file:
                for chunk in response.iter_raw():
                    file.write(chunk)
        part.replace(dest)
