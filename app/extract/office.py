"""DOCX and PPTX extractors.

DOCX goes through python-docx because it walks the body in document order, so
paragraphs and tables interleave correctly. mammoth is the fallback: it keeps
inline styling but its markdown writer flattens tables into bare paragraphs,
which is why it is not the primary route.
"""

from __future__ import annotations

import io

import docx
import mammoth
import pptx
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.extract.base import ExtractedDoc, ExtractorError, PageResult

_HEADING_PREFIX = "Heading "
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract_docx(data: bytes) -> ExtractedDoc:
    try:
        markdown = _docx_markdown(data)
        engine = "python-docx"
    except Exception:
        try:
            markdown = mammoth.convert_to_markdown(io.BytesIO(data)).value
            engine = "mammoth"
        except Exception as exc:
            raise ExtractorError(f"could not read docx: {type(exc).__name__}") from exc
    return _single_page(markdown, engine)


def extract_pptx(data: bytes) -> ExtractedDoc:
    try:
        presentation = pptx.Presentation(io.BytesIO(data))
    except Exception as exc:
        raise ExtractorError(f"could not read pptx: {type(exc).__name__}") from exc

    blocks: list[str] = []
    for number, slide in enumerate(presentation.slides, start=1):
        blocks.append(f"## Slide {number}")
        for shape in slide.shapes:
            if getattr(shape, "has_table", False):
                rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
                table = _table_to_markdown(rows)
                if table:
                    blocks.append(table)
            elif getattr(shape, "has_text_frame", False):
                for line in shape.text_frame.text.splitlines():
                    if line.strip():
                        blocks.append(line.strip())
    return _single_page("\n\n".join(blocks), "python-pptx")


def _docx_markdown(data: bytes) -> str:
    document = docx.Document(io.BytesIO(data))
    blocks: list[str] = []
    for child in document.element.body.iterchildren():
        if child.tag == f"{_W}p":
            paragraph = Paragraph(child, document)
            text = paragraph.text.strip()
            if not text:
                continue
            level = _heading_level(paragraph)
            blocks.append(f"{'#' * level} {text}" if level else text)
        elif child.tag == f"{_W}tbl":
            rows = [[cell.text for cell in row.cells] for row in Table(child, document).rows]
            table = _table_to_markdown(rows)
            if table:
                blocks.append(table)
    return "\n\n".join(blocks)


def _heading_level(paragraph: Paragraph) -> int:
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    if style == "Title":
        return 1
    if style.startswith(_HEADING_PREFIX):
        suffix = style.removeprefix(_HEADING_PREFIX).strip()
        if suffix.isdigit():
            return max(1, min(6, int(suffix)))
    return 0


def _table_to_markdown(rows: list[list[str]]) -> str:
    rows = [[cell.strip() for cell in row] for row in rows]
    rows = [row for row in rows if any(row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    padded = [row + [""] * (width - len(row)) for row in rows]

    def cell(value: str) -> str:
        return value.replace("|", r"\|")

    lines = ["| " + " | ".join(cell(value) for value in padded[0]) + " |"]
    lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
    lines += ["| " + " | ".join(cell(value) for value in row) + " |" for row in padded[1:]]
    return "\n".join(lines)


def _single_page(markdown: str, engine: str) -> ExtractedDoc:
    markdown = markdown.strip()
    if not markdown:
        return ExtractedDoc(
            markdown="",
            engine=engine,
            page_results=[PageResult(1, "failed", 0, "no text extracted")],
        )
    return ExtractedDoc(
        markdown=markdown,
        engine=engine,
        page_results=[PageResult(1, engine, len(markdown), None)],
    )
