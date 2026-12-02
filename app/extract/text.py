"""Plain-text, Markdown and CSV extractor.

All three types are decoded as UTF-8 (BOM stripped) and normalised to LF.
TEXT is trimmed to a single trailing newline; MARKDOWN passes through unchanged;
CSV is re-emitted as a GFM pipe table.
"""

from __future__ import annotations

import csv
import io

from app.detect import DocumentType
from app.extract.base import ExtractedDoc, ExtractorError, PageResult

_SUPPORTED = (DocumentType.TEXT, DocumentType.MARKDOWN, DocumentType.CSV)


def extract_text(data: bytes, doc_type: DocumentType) -> ExtractedDoc:
    if doc_type not in _SUPPORTED:
        raise ExtractorError(f"text extractor cannot handle {doc_type}")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExtractorError("file is not valid UTF-8") from exc
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    engine = "csv" if doc_type is DocumentType.CSV else "text"
    if not text.strip():
        return ExtractedDoc(
            markdown="",
            engine=engine,
            page_results=[PageResult(page=1, engine="failed", chars=0, error="empty file")],
        )
    if doc_type is DocumentType.TEXT:
        markdown = text.rstrip() + "\n"
    elif doc_type is DocumentType.MARKDOWN:
        markdown = text
    else:
        markdown = _csv_to_gfm(text)
    return ExtractedDoc(
        markdown=markdown,
        engine=engine,
        page_results=[PageResult(page=1, engine=engine, chars=len(markdown), error=None)],
    )


def _csv_to_gfm(text: str) -> str:
    rows = list(csv.reader(io.StringIO(text)))
    width = max((len(row) for row in rows), default=0)
    rows = [row + [""] * (width - len(row)) for row in rows]

    def cell(value: str) -> str:
        return value.replace("|", "\\|")

    lines = ["| " + " | ".join(cell(c) for c in rows[0]) + " |"]
    lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
    for row in rows[1:]:
        lines.append("| " + " | ".join(cell(c) for c in row) + " |")
    return "\n".join(lines)
