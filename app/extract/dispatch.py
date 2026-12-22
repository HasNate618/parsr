"""Route a detected document to its extractor."""

from __future__ import annotations

import asyncio

from app.config import Settings
from app.detect import DocumentType, detect_type
from app.extract.audio import extract_audio
from app.extract.base import ExtractedDoc, UnsupportedType
from app.extract.htmlfile import extract_html
from app.extract.images import extract_image
from app.extract.office import extract_docx, extract_pptx
from app.extract.pdf import ParseClientLike, extract_pdf
from app.extract.text import extract_text

LEGACY_OFFICE_MESSAGE = (
    "legacy Office files (.ppt/.doc/.xls) are not supported; save the file as "
    ".pptx and try again"
)


async def extract(
    data: bytes,
    filename: str | None,
    settings: Settings,
    client: ParseClientLike,
    options: dict | None = None,
    transcribe_client: object | None = None,
) -> ExtractedDoc:
    doc_type = detect_type(data, filename)
    match doc_type:
        case DocumentType.PDF:
            return await extract_pdf(data, settings, client)
        case DocumentType.IMAGE:
            return await extract_image(data, settings, client)
        case DocumentType.AUDIO:
            if transcribe_client is None:
                raise ExtractorError("audio transcription is not configured")
            return await extract_audio(data, filename, settings, transcribe_client, options)
        case DocumentType.DOCX:
            return await asyncio.to_thread(extract_docx, data)
        case DocumentType.PPTX:
            return await asyncio.to_thread(extract_pptx, data)
        case DocumentType.HTML:
            return await asyncio.to_thread(extract_html, data)
        case DocumentType.TEXT | DocumentType.MARKDOWN | DocumentType.CSV:
            return await asyncio.to_thread(extract_text, data, doc_type)
        case DocumentType.LEGACY_OFFICE:
            raise UnsupportedType(LEGACY_OFFICE_MESSAGE)
        case _:
            raise UnsupportedType("unsupported file type")
