"""JPEG image extractor.

One JPEG through the parse client; the reply is normalised through the HTML
table converter.
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings
from app.extract.base import ExtractedDoc, PageResult
from app.markdown.tables import html_tables_to_markdown


class ParseClientLike(Protocol):
    async def parse_image(self, image: bytes, mime: str = "image/jpeg") -> str: ...


async def extract_image(data: bytes, settings: Settings, client: ParseClientLike) -> ExtractedDoc:
    try:
        text = (await client.parse_image(data, "image/jpeg")).strip()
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
