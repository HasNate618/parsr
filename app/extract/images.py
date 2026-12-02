"""Image extractor.

Parse takes a JPEG data URL, so every raster format is normalised to JPEG here
rather than refusing the ones a browser or clipboard hands us. The reply goes
through the HTML table converter like every other text result.
"""

from __future__ import annotations

import asyncio
import io
from typing import Protocol

from PIL import Image, UnidentifiedImageError

from app.config import Settings
from app.extract.base import ExtractedDoc, PageResult, UnsupportedType
from app.markdown.tables import html_tables_to_markdown


class ParseClientLike(Protocol):
    async def parse_image(self, image: bytes, mime: str = "image/jpeg") -> str: ...


def to_jpeg(data: bytes) -> bytes:
    """Re-encode any format Pillow understands as JPEG on a white background."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            rgb = image.convert("RGB")
            buffer = io.BytesIO()
            rgb.save(buffer, format="JPEG", quality=92)
            return buffer.getvalue()
    except Image.DecompressionBombError as exc:
        raise UnsupportedType("image is too large to convert") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise UnsupportedType(f"could not read image: {type(exc).__name__}") from exc


async def extract_image(data: bytes, settings: Settings, client: ParseClientLike) -> ExtractedDoc:
    jpeg = await asyncio.to_thread(to_jpeg, data)
    try:
        text = (await client.parse_image(jpeg, "image/jpeg")).strip()
    except Exception as exc:
        return ExtractedDoc(
            markdown="",
            engine="parse",
            page_results=[PageResult(1, "failed", 0, type(exc).__name__)],
        )
    text = html_tables_to_markdown(text).strip()
    if not text:
        return ExtractedDoc(
            markdown="",
            engine="parse",
            page_results=[PageResult(1, "failed", 0, "empty response")],
        )
    return ExtractedDoc(
        markdown=text,
        engine="parse",
        page_results=[PageResult(1, "parse", len(text), None)],
    )
