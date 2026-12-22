"""Audio transcription via Cohere Transcribe 2.

Anything Cohere does not take as-is (m4a, aac, opus, wma, aiff, ...) is
transcoded with ffmpeg to 16 kHz mono WAV; anything over the 25 MB request
limit is re-encoded down until it fits. The transcript is then rendered in the
output format the uploader chose: plain text, timestamped markdown, SRT, or
VTT.
"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
from pathlib import Path

from app.config import Settings
from app.detect import DocumentType, sniff_magic
from app.extract.base import ExtractedDoc, ExtractorError, PageResult

ENGINE = "cohere-transcribe"

# Extensions Cohere's endpoint accepts without conversion (flac, mp3, mpeg,
# mpga, ogg, wav). Everything else goes through ffmpeg.
_DIRECTLY_SUPPORTED = {".wav", ".flac", ".mp3", ".mpga", ".mpeg", ".mp2", ".ogg", ".oga"}

AUDIO_FORMATS = ("text", "md", "srt", "vtt")
TRANSCRIPT_MODES = ("verbatim", "clean")

_CONVERSION_TIMEOUT = 600.0
# Re-encode ladder for files that still do not fit after the first pass.
_FIT_LADDER = (
    ("wav", ["-c:a", "pcm_s16le"]),
    ("mp3", ["-c:a", "libmp3lame", "-b:a", "64k"]),
    ("mp3", ["-c:a", "libmp3lame", "-b:a", "32k"]),
)

# A new markdown paragraph after a pause this long, or after this many words.
_PARAGRAPH_GAP = 2.0
_PARAGRAPH_WORDS = 60
# Subtitle cues: split on pauses, or when a cue gets too long to read.
_CUE_GAP = 0.7
_CUE_WORDS = 12
_CUE_SECONDS = 7.0


class TranscribeClientLike:
    async def transcribe(self, audio: bytes, filename: str, transcript_mode: str = "verbatim") -> dict:
        raise NotImplementedError


async def extract_audio(
    data: bytes,
    filename: str | None,
    settings: Settings,
    client: TranscribeClientLike,
    options: dict | None = None,
) -> ExtractedDoc:
    options = options or {}
    fmt = options.get("format", "text")
    mode = options.get("transcript_mode", "verbatim")
    if fmt not in AUDIO_FORMATS:
        raise ExtractorError(f"unknown audio output format: {fmt!r}")
    if mode not in TRANSCRIPT_MODES:
        raise ExtractorError(f"unknown transcript mode: {mode!r}")

    audio, name = await _prepare(data, filename, settings)
    payload = await client.transcribe(audio, name, mode)

    words = _words_of(payload)
    text = (payload.get("text") or "").strip()
    if not text and not words:
        raise ExtractorError("transcription came back empty")

    markdown = _render(fmt, text, words, payload.get("duration"))
    return ExtractedDoc(
        markdown=markdown,
        engine=ENGINE,
        page_results=[PageResult(1, ENGINE, len(markdown))],
    )


def _words_of(payload: dict) -> list[dict]:
    """Word-level timestamps when present; segment starts otherwise."""
    words = payload.get("words")
    if isinstance(words, list) and words:
        cleaned = []
        for item in words:
            if isinstance(item, dict) and item.get("word"):
                cleaned.append(
                    {
                        "word": str(item["word"]),
                        "start": float(item.get("start") or 0.0),
                        "end": float(item.get("end") or item.get("start") or 0.0),
                    }
                )
        if cleaned:
            return cleaned
    segments = payload.get("segments")
    if isinstance(segments, list):
        cleaned = []
        for item in segments:
            if isinstance(item, dict) and item.get("text"):
                for piece in str(item["text"]).split():
                    cleaned.append({"word": piece, "start": float(item.get("start") or 0.0), "end": float(item.get("end") or 0.0)})
        return cleaned
    return []


async def _prepare(data: bytes, filename: str | None, settings: Settings) -> tuple[bytes, str]:
    """Return (bytes, filename) ready for the API: supported container, under
    the size limit."""
    suffix = _suffix(data, filename)
    if suffix in _DIRECTLY_SUPPORTED and len(data) <= settings.audio_max_bytes:
        return data, filename or f"audio{suffix}"

    converted = await asyncio.to_thread(_convert, data, settings.audio_max_bytes)
    return converted


def _suffix(data: bytes, filename: str | None) -> str:
    if sniff_magic(data) == DocumentType.AUDIO and filename:
        suffix = Path(filename).suffix.lower()
        if suffix:
            return suffix
    return Path(filename).suffix.lower() if filename else ""


def _convert(data: bytes, max_bytes: int) -> tuple[bytes, str]:
    """Transcode through ffmpeg until the result fits the request limit."""
    with tempfile.TemporaryDirectory(prefix="parsr-audio-") as workdir:
        work = Path(workdir)
        source = work / "input"
        source.write_bytes(data)
        for extension, codec in _FIT_LADDER:
            target = work / f"output.{extension}"
            command = [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source),
                "-vn", "-ar", "16000", "-ac", "1",
                *codec,
                str(target),
            ]
            try:
                result = subprocess.run(command, capture_output=True, timeout=_CONVERSION_TIMEOUT)
            except FileNotFoundError as exc:
                raise ExtractorError("ffmpeg is not available; cannot convert this audio format") from exc
            except subprocess.TimeoutExpired as exc:
                raise ExtractorError("audio conversion timed out") from exc
            if result.returncode != 0:
                detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
                raise ExtractorError(
                    "ffmpeg could not read the audio" + (f": {detail[-1]}" if detail else "")
                )
            converted = target.read_bytes()
            if len(converted) <= max_bytes:
                return converted, f"audio.{extension}"
        raise ExtractorError(
            "recording is too long to transcribe in one request; split it into shorter files"
        )


# ── rendering ──────────────────────────────────────────────────────────────


def _clock(seconds: float, separator: str = ",") -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    whole, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole:02d}{separator}{millis:03d}"


def _group(words: list[dict], gap: float, max_words: int, max_seconds: float) -> list[dict]:
    """Split word timings into chunks: new chunk on a pause, a word cap, or a
    time cap."""
    chunks: list[dict] = []
    current: dict | None = None
    for word in words:
        if (
            current is None
            or word["start"] - current["end"] > gap
            or len(current["words"]) >= max_words
            or current["end"] - current["start"] >= max_seconds
        ):
            if current is not None:
                chunks.append(current)
            current = {"start": word["start"], "end": word["end"], "words": [word["word"]]}
        else:
            current["end"] = word["end"]
            current["words"].append(word["word"])
    if current is not None:
        chunks.append(current)
    return chunks


def _render(fmt: str, text: str, words: list[dict], duration: float | None) -> str:
    if fmt == "text":
        return text
    if not words:
        # No timings (older model or segment-less reply): one undated block.
        if fmt == "md":
            return text
        if fmt == "srt":
            end = duration or 0.0
            return f"1\n{_clock(0.0)} --> {_clock(end)}\n{text}\n"
        return f"WEBVTT\n\n1\n{_clock(0.0, '.')} --> {_clock(duration or 0.0, '.')}\n{text}\n"

    if fmt == "md":
        paragraphs = _group(words, _PARAGRAPH_GAP, _PARAGRAPH_WORDS, 1e9)
        return "\n\n".join(
            f"[{_clock(chunk['start'])}] {' '.join(chunk['words'])}" for chunk in paragraphs
        )

    cues = _group(words, _CUE_GAP, _CUE_WORDS, _CUE_SECONDS)
    if fmt == "srt":
        lines = []
        for index, cue in enumerate(cues, start=1):
            lines.append(f"{index}\n{_clock(cue['start'])} --> {_clock(cue['end'])}\n{' '.join(cue['words'])}\n")
        return "\n".join(lines)
    body = []
    for index, cue in enumerate(cues, start=1):
        body.append(f"{index}\n{_clock(cue['start'], '.')} --> {_clock(cue['end'], '.')}\n{' '.join(cue['words'])}\n")
    return "WEBVTT\n\n" + "\n".join(body)
