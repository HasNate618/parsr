"""Cohere clients.

`ParseClient`: one HTTP call per page image, POST /v2/parse with a base64 data
URL. `TranscribeClient`: POST /v2/audio/transcriptions with the audio file as
multipart. Both retry transport errors and retryable statuses with backoff;
non-retryable 4xx fails immediately. The API key is never included in any
message or log line.
"""

from __future__ import annotations

import asyncio
import base64
import time
from collections import deque
from typing import Any

import httpx

from app.config import Settings

RETRYABLE_STATUS: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})


def _now() -> float:
    return time.monotonic()


def is_retryable_status(status: int) -> bool:
    return status in RETRYABLE_STATUS


def backoff_delay(attempt: int, backoff: float, retry_after: str | None) -> float:
    if retry_after is not None:
        try:
            return max(0.0, float(retry_after))
        except (TypeError, ValueError):
            pass
    return max(0.0, backoff * (attempt + 1))


class ParseError(Exception):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class ParseClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._semaphore = asyncio.Semaphore(settings.parse_concurrency)
        self._window: deque[float] = deque()
        self._window_lock = asyncio.Lock()

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: dict[str, Any] = {
                "base_url": "https://api.cohere.com",
                "timeout": self._settings.page_timeout,
            }
            if self._transport is not None:
                kwargs["transport"] = self._transport
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def _acquire_window(self) -> None:
        rpm = self._settings.parse_rpm
        if rpm <= 0:
            return
        async with self._window_lock:
            now = _now()
            while self._window and now - self._window[0] >= 60.0:
                self._window.popleft()
            if len(self._window) >= rpm:
                wait = 60.0 - (now - self._window[0])
                if wait > 0:
                    await asyncio.sleep(wait)
                now = _now()
                while self._window and now - self._window[0] >= 60.0:
                    self._window.popleft()
            self._window.append(_now())

    async def parse_image(self, image: bytes, mime: str = "image/jpeg") -> str:
        key = self._settings.co_api_key.get_secret_value()
        if not key:
            raise ParseError("CO_API_KEY is not set")

        payload = {
            "model": self._settings.parse_model,
            "document": {
                "type": "image_url",
                "image_url": f"data:{mime};base64,{base64.b64encode(image).decode()}",
            },
        }
        headers = {"Authorization": f"Bearer {key}"}
        client = self._get_client()

        last_error: Exception | httpx.Response | None = None
        for attempt in range(self._settings.parse_retries + 1):
            async with self._semaphore:
                await self._acquire_window()
                try:
                    response = await client.post("/v2/parse", json=payload, headers=headers)
                except (httpx.TransportError, httpx.TimeoutException) as exc:
                    last_error = exc
                    await asyncio.sleep(backoff_delay(attempt, self._settings.retry_backoff, None))
                    continue

                if is_retryable_status(response.status_code):
                    last_error = response
                    await asyncio.sleep(
                        backoff_delay(attempt, self._settings.retry_backoff, response.headers.get("retry-after"))
                    )
                    continue

                if response.status_code >= 400:
                    raise ParseError(f"Cohere parse failed: HTTP {response.status_code}", retryable=False)

                data = response.json()
                pages = data.get("pages") if isinstance(data, dict) else None
                if not pages:
                    return ""
                first = pages[0]
                markdown = first.get("markdown") if isinstance(first, dict) else None
                content = markdown.get("content") if isinstance(markdown, dict) else None
                return content or ""

        if isinstance(last_error, Exception):
            message = f"Cohere parse failed: {type(last_error).__name__}"
        elif last_error is not None:
            message = f"Cohere parse failed: HTTP {last_error.status_code} ({type(last_error).__name__})"
        else:
            message = "Cohere parse failed"
        raise ParseError(message, retryable=True)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


class TranscribeError(Exception):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class TranscribeClient:
    """Cohere Transcribe 2: audio in, text and word timestamps out."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._semaphore = asyncio.Semaphore(settings.transcribe_concurrency)

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: dict[str, Any] = {
                "base_url": "https://api.cohere.com",
                "timeout": self._settings.page_timeout,
            }
            if self._transport is not None:
                kwargs["transport"] = self._transport
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def transcribe(
        self, audio: bytes, filename: str, transcript_mode: str = "verbatim"
    ) -> dict:
        """POST the audio file; returns the verbose_json payload (text, duration,
        language, words)."""
        key = self._settings.co_api_key.get_secret_value()
        if not key:
            raise TranscribeError("CO_API_KEY is not set")

        fields = {
            "model": self._settings.transcribe_model,
            "language": self._settings.transcribe_language,
            "response_format": "verbose_json",
            "timestamp_granularities[]": "word",
            "transcript_mode": transcript_mode,
        }
        headers = {"Authorization": f"Bearer {key}"}
        client = self._get_client()

        last_error: Exception | httpx.Response | None = None
        for attempt in range(self._settings.parse_retries + 1):
            async with self._semaphore:
                try:
                    response = await client.post(
                        "/v2/audio/transcriptions",
                        data=fields,
                        files={"file": (filename, audio)},
                        headers=headers,
                    )
                except (httpx.TransportError, httpx.TimeoutException) as exc:
                    last_error = exc
                    await asyncio.sleep(backoff_delay(attempt, self._settings.retry_backoff, None))
                    continue

                if is_retryable_status(response.status_code):
                    last_error = response
                    await asyncio.sleep(
                        backoff_delay(attempt, self._settings.retry_backoff, response.headers.get("retry-after"))
                    )
                    continue

                if response.status_code >= 400:
                    detail = ""
                    try:
                        detail = response.json().get("message", "")
                    except ValueError:
                        detail = response.text[:200]
                    raise TranscribeError(
                        f"Cohere transcribe failed: HTTP {response.status_code}"
                        + (f" ({detail})" if detail else ""),
                        retryable=False,
                    )

                data = response.json()
                if not isinstance(data, dict) or not data.get("text"):
                    raise TranscribeError("Cohere transcribe returned no text", retryable=False)
                return data

        if isinstance(last_error, Exception):
            message = f"Cohere transcribe failed: {type(last_error).__name__}"
        elif last_error is not None:
            message = f"Cohere transcribe failed: HTTP {last_error.status_code} ({type(last_error).__name__})"
        else:
            message = "Cohere transcribe failed"
        raise TranscribeError(message, retryable=True)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
