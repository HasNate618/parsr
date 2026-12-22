import base64
import json

import httpx
import pytest
from pydantic import SecretStr

from app import cohere
from app.cohere import ParseClient, ParseError, TranscribeClient, TranscribeError, backoff_delay, is_retryable_status
from app.config import Settings


async def _noop(seconds):
    return None


def make_settings(**over):
    values = {
        "co_api_key": SecretStr("k"),
        "parse_retries": 3,
        "retry_backoff": 1.5,
        "parse_concurrency": 20,
        "per_doc_parallelism": 8,
        "parse_rpm": 1000,
        "page_timeout": 120.0,
    }
    values.update(over)
    return Settings(**values)


def response(status=200, body=None, headers=None):
    if body is None:
        body = {"pages": [{"markdown": {"content": "ok"}}]}
    return httpx.Response(status_code=status, json=body, headers=headers)


class Recorder:
    def __init__(self, actions):
        self.actions = list(actions)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        action = self.actions.pop(0) if len(self.actions) > 1 else self.actions[0]
        if isinstance(action, Exception):
            raise action
        return action


def client_for(recorder, **over):
    return ParseClient(make_settings(**over), transport=httpx.MockTransport(recorder))


def test_backoff_helpers():
    assert is_retryable_status(408) and is_retryable_status(429) and is_retryable_status(503)
    assert not is_retryable_status(400) and not is_retryable_status(413)
    assert not is_retryable_status(422) and not is_retryable_status(404)
    assert backoff_delay(0, 1.5, "7") == 7.0
    assert backoff_delay(1, 1.5, None) == 3.0
    assert backoff_delay(2, 1.5, "0") == 0.0
    assert backoff_delay(0, 1.5, "garbage") == 1.5


async def test_parse_returns_page_markdown():
    rec = Recorder([response(200, {"pages": [{"markdown": {"content": "## hi"}}]})])
    assert await client_for(rec).parse_image(b"\xff\xd8\xff") == "## hi"


async def test_request_matches_the_cohere_contract():
    rec = Recorder([response()])
    await client_for(rec).parse_image(b"abc")
    request = rec.requests[0]
    body = json.loads(request.content)
    assert str(request.url) == "https://api.cohere.com/v2/parse"
    assert request.method == "POST"
    assert body["model"] == "parse-v5.1"
    assert body["document"]["type"] == "image_url"
    assert body["document"]["image_url"] == "data:image/jpeg;base64," + base64.b64encode(b"abc").decode()
    assert request.headers["authorization"] == "Bearer k"


async def test_429_retry_after_is_honoured_then_succeeds(monkeypatch):
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(cohere.asyncio, "sleep", fake_sleep)
    rec = Recorder([response(429, headers={"retry-after": "2"}), response(200)])
    assert await client_for(rec).parse_image(b"img") == "ok"
    assert sleeps == [2.0]
    assert len(rec.requests) == 2


async def test_503_is_retried_until_success(monkeypatch):
    monkeypatch.setattr(cohere.asyncio, "sleep", _noop)
    rec = Recorder([response(503), response(503), response(200)])
    assert await client_for(rec).parse_image(b"img") == "ok"
    assert len(rec.requests) == 3


async def test_400_is_not_retried(monkeypatch):
    monkeypatch.setattr(cohere.asyncio, "sleep", _noop)
    rec = Recorder([response(400)])
    with pytest.raises(ParseError) as err:
        await client_for(rec).parse_image(b"img")
    assert err.value.retryable is False
    assert len(rec.requests) == 1


async def test_transient_errors_are_retried_then_raised(monkeypatch):
    monkeypatch.setattr(cohere.asyncio, "sleep", _noop)
    rec = Recorder([httpx.ConnectError("dns")])
    with pytest.raises(ParseError) as err:
        await client_for(rec, parse_retries=3).parse_image(b"img")
    assert err.value.retryable is True
    assert len(rec.requests) == 4


async def test_read_timeout_is_retried(monkeypatch):
    monkeypatch.setattr(cohere.asyncio, "sleep", _noop)
    rec = Recorder([httpx.ReadTimeout("t"), response(200)])
    assert await client_for(rec).parse_image(b"img") == "ok"


async def test_missing_key_fails_without_a_request():
    rec = Recorder([response()])
    with pytest.raises(ParseError):
        await client_for(rec, co_api_key=SecretStr("")).parse_image(b"img")
    assert rec.requests == []


async def test_empty_pages_yield_an_empty_string():
    rec = Recorder([response(200, {"pages": []})])
    assert await client_for(rec).parse_image(b"img") == ""


async def test_rpm_window_delays_the_call_over_budget(monkeypatch):
    clock = [0.0]
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(cohere.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(cohere, "_now", lambda: clock[0])
    rec = Recorder([response(200)])
    client = client_for(rec, parse_rpm=2)
    for _ in range(3):
        await client.parse_image(b"img")
    assert len(rec.requests) == 3
    assert sleeps == [60.0]


async def test_aclose_is_safe_before_any_request():
    await client_for(Recorder([response()])).aclose()


# ── TranscribeClient ────────────────────────────────────────────────────


def transcribe_response(status=200, body=None):
    if body is None:
        body = {"text": "hello world", "duration": 1.2, "language": "en", "words": []}
    return httpx.Response(status_code=status, json=body)


def transcribe_client_for(recorder, **over):
    return TranscribeClient(make_settings(**over), transport=httpx.MockTransport(recorder))


async def test_transcribe_request_matches_the_cohere_contract():
    rec = Recorder([transcribe_response()])
    result = await transcribe_client_for(rec).transcribe(b"RIFFdata", "clip.wav", "clean")
    request = rec.requests[0]
    assert str(request.url) == "https://api.cohere.com/v2/audio/transcriptions"
    assert request.method == "POST"
    assert request.headers["authorization"] == "Bearer k"
    body = request.content.decode("utf-8", "replace")
    assert "name=\"model\"" in body and "cohere-transcribe-2.0" in body
    assert "name=\"language\"" in body and "auto" in body
    assert "name=\"response_format\"" in body and "verbose_json" in body
    assert "name=\"timestamp_granularities[]\"" in body and "word" in body
    assert "name=\"transcript_mode\"" in body and "clean" in body
    assert "filename=\"clip.wav\"" in body
    assert result["text"] == "hello world"


async def test_transcribe_retries_429_then_succeeds(monkeypatch):
    monkeypatch.setattr(cohere.asyncio, "sleep", _noop)
    rec = Recorder([transcribe_response(429), transcribe_response()])
    assert await transcribe_client_for(rec).transcribe(b"a", "a.wav") == {
        "text": "hello world", "duration": 1.2, "language": "en", "words": [],
    }
    assert len(rec.requests) == 2


async def test_transcribe_400_is_not_retried(monkeypatch):
    monkeypatch.setattr(cohere.asyncio, "sleep", _noop)
    rec = Recorder([transcribe_response(400, {"message": "bad file"})])
    with pytest.raises(TranscribeError) as err:
        await transcribe_client_for(rec).transcribe(b"a", "a.wav")
    assert err.value.retryable is False
    assert "bad file" in str(err.value)
    assert len(rec.requests) == 1


async def test_transcribe_empty_text_fails(monkeypatch):
    monkeypatch.setattr(cohere.asyncio, "sleep", _noop)
    rec = Recorder([transcribe_response(200, {"text": ""})])
    with pytest.raises(TranscribeError):
        await transcribe_client_for(rec).transcribe(b"a", "a.wav")


async def test_transcribe_missing_key_fails_without_a_request():
    rec = Recorder([transcribe_response()])
    with pytest.raises(TranscribeError):
        await transcribe_client_for(rec, co_api_key=SecretStr("")).transcribe(b"a", "a.wav")
    assert rec.requests == []
