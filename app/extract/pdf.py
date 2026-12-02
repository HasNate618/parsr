"""PDF extractor.

Renders each page to a JPEG, asks the parse client for markdown per page, and
falls back to PyMuPDF text extraction when the client fails or returns nothing.
"""

from __future__ import annotations

import asyncio
from typing import Protocol

import fitz

from app.config import Settings
from app.extract.base import ExtractedDoc, ExtractorError, PageResult, TooManyPages
from app.markdown.pages import render_pages
from app.markdown.tables import html_tables_to_markdown


class ParseClientLike(Protocol):
    async def parse_image(self, image: bytes, mime: str = "image/jpeg") -> str: ...


def _render_pages(doc, dpi: int = 150) -> list[bytes]:
    return [page.get_pixmap(dpi=dpi).tobytes("jpeg") for page in doc]


async def _extract_page(
    index: int,
    images: list[bytes],
    doc,
    client: ParseClientLike,
    semaphore: asyncio.Semaphore,
) -> tuple[PageResult, str]:
    async with semaphore:
        error: str | None = None
        text = ""
        try:
            text = (await client.parse_image(images[index])).strip()
        except Exception as exc:
            error = type(exc).__name__
        if text:
            return PageResult(page=index + 1, engine="parse", chars=len(text), error=None), text
        if error is None:
            error = "empty response"
        fallback = doc[index].get_text().strip()
        if fallback:
            return PageResult(page=index + 1, engine="pymupdf", chars=len(fallback), error=error), fallback
        return PageResult(page=index + 1, engine="failed", chars=0, error=error), ""


async def extract_pdf(data: bytes, settings: Settings, client: ParseClientLike) -> ExtractedDoc:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ExtractorError(f"not a valid PDF: {type(exc).__name__}") from exc
    try:
        total = doc.page_count
        if total > settings.max_pages:
            raise TooManyPages(total, settings.max_pages)
        images = await asyncio.to_thread(_render_pages, doc)
        semaphore = asyncio.Semaphore(settings.per_doc_parallelism)
        results = await asyncio.gather(
            *(_extract_page(i, images, doc, client, semaphore) for i in range(total))
        )
        page_results = [result for result, _ in results]
        texts = [text for _, text in results]
        markdown = html_tables_to_markdown(render_pages(texts, markers=settings.page_markers))
        return ExtractedDoc(markdown=markdown, engine="parse", page_results=page_results)
    finally:
        doc.close()
