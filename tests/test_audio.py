import shutil
import subprocess

import pytest

from app.config import Settings
from app.extract.audio import (
    ExtractorError,
    _clock,
    _group,
    _render,
    extract_audio,
)
from app.extract.base import PageResult
from pydantic import SecretStr


def make_settings(**over):
    values = {"co_api_key": SecretStr("k"), "audio_max_bytes": 25 * 1024 * 1024}
    values.update(over)
    return Settings(**values)


WORDS = [
    {"word": "hello", "start": 0.0, "end": 0.4},
    {"word": "there", "start": 0.5, "end": 0.9},
    {"word": "long", "start": 3.0, "end": 3.3},
    {"word": "pause", "start": 3.4, "end": 3.8},
]


class FakeTranscribe:
    def __init__(self, payload=None):
        self.payload = payload or {
            "text": "hello there long pause",
            "duration": 3.8,
            "language": "en",
            "words": WORDS,
        }
        self.calls = []

    async def transcribe(self, audio, filename, transcript_mode="verbatim"):
        self.calls.append((audio, filename, transcript_mode))
        return self.payload


# ── detection of audio containers happens in test_detect; here: rendering ──


def test_clock_formats():
    assert _clock(0.0) == "00:00:00,000"
    assert _clock(3661.5) == "01:01:01,500"
    assert _clock(1.234, ".") == "00:00:01.234"


def test_group_splits_on_pauses_and_caps():
    chunks = _group(WORDS, gap=2.0, max_words=60, max_seconds=1e9)
    assert [c["words"] for c in chunks] == [["hello", "there"], ["long", "pause"]]
    capped = _group(WORDS, gap=0.1, max_words=1, max_seconds=1e9)
    assert len(capped) == 4


def test_render_text_is_the_bare_transcript():
    assert _render("text", "hello there", WORDS, 1.0) == "hello there"


def test_render_markdown_has_timestamped_paragraphs():
    out = _render("md", "hello there long pause", WORDS, 3.8)
    assert out == "[00:00:00,000] hello there\n\n[00:00:03,000] long pause"


def test_render_srt_and_vtt():
    srt = _render("srt", "hello there", WORDS, 3.8)
    assert srt.startswith("1\n00:00:00,000 --> 00:00:00,900\nhello there\n")
    assert "2\n00:00:03,000 --> 00:00:03,800\nlong pause" in srt
    vtt = _render("vtt", "hello there", WORDS, 3.8)
    assert vtt.startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:00.900\n")


def test_render_without_timings_falls_back_to_undated_text():
    assert _render("md", "plain", [], None) == "plain"
    assert _render("srt", "plain", [], 2.0) == "1\n00:00:00,000 --> 00:00:02,000\nplain\n"
    assert _render("vtt", "plain", [], 2.0).startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:02.000\n")


async def test_extract_audio_renders_the_chosen_format():
    client = FakeTranscribe()
    doc = await extract_audio(b"RIFF....WAVE", "clip.wav", make_settings(), client, {"format": "srt"})
    assert doc.engine == "cohere-transcribe"
    assert doc.page_results == [PageResult(1, "cohere-transcribe", len(doc.markdown))]
    assert doc.markdown.startswith("1\n00:00:00,000 -->")
    assert client.calls[0][1] == "clip.wav"
    assert client.calls[0][2] == "verbatim"


async def test_extract_audio_passes_the_transcript_mode():
    client = FakeTranscribe()
    await extract_audio(b"RIFF....WAVE", "clip.wav", make_settings(), client, {"transcript_mode": "clean"})
    assert client.calls[0][2] == "clean"


async def test_extract_audio_rejects_unknown_options():
    client = FakeTranscribe()
    with pytest.raises(ExtractorError):
        await extract_audio(b"x", "a.wav", make_settings(), client, {"format": "pdf"})
    with pytest.raises(ExtractorError):
        await extract_audio(b"x", "a.wav", make_settings(), client, {"transcript_mode": "loud"})


async def test_extract_audio_fails_on_empty_transcription():
    client = FakeTranscribe({"text": "", "words": [], "duration": 0})
    with pytest.raises(ExtractorError):
        await extract_audio(b"RIFF....WAVE", "clip.wav", make_settings(), client)


# ── ffmpeg conversion ────────────────────────────────────────────────────

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@needs_ffmpeg
async def test_unsupported_format_is_converted_to_wav():
    source = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=1", "-ar", "44100", "-ac", "2", "-f", "wav", "pipe:1"],
        capture_output=True, check=True,
    ).stdout
    assert source[:4] == b"RIFF"
    client = FakeTranscribe()
    # Named .m4a but the bytes are what they are; the suffix decides the path.
    doc = await extract_audio(source, "clip.m4a", make_settings(), client)
    audio, filename, _ = client.calls[0]
    assert audio[:4] == b"RIFF" and filename == "audio.wav"
    assert doc.markdown == "hello there long pause"


@needs_ffmpeg
async def test_supported_format_under_the_limit_is_sent_as_is():
    source = b"RIFF....WAVEdata"
    client = FakeTranscribe()
    await extract_audio(source, "clip.wav", make_settings(), client)
    assert client.calls[0][0] == source
    assert client.calls[0][1] == "clip.wav"


@needs_ffmpeg
async def test_webm_audio_track_is_extracted():
    source = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=1", "-c:a", "libopus", "-f", "webm", "pipe:1"],
        capture_output=True, check=True,
    ).stdout
    assert source[:4] == b"\x1a\x45\xdf\xa3"
    client = FakeTranscribe()
    doc = await extract_audio(source, "commercial.webm", make_settings(), client)
    audio, filename, _ = client.calls[0]
    assert audio[:4] == b"RIFF" and filename == "audio.wav"
    assert doc.markdown == "hello there long pause"


@needs_ffmpeg
async def test_oversized_recording_fails_with_a_clear_message():
    source = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=1", "-f", "wav", "pipe:1"],
        capture_output=True, check=True,
    ).stdout
    client = FakeTranscribe()
    with pytest.raises(ExtractorError, match="too long"):
        await extract_audio(source, "clip.wav", make_settings(audio_max_bytes=10), client)
