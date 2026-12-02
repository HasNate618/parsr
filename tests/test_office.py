import io

import docx
import pytest
from pptx import Presentation
from pptx.util import Inches

from app.extract.base import ExtractorError, PageResult
from app.extract.office import extract_docx, extract_pptx


def make_docx() -> bytes:
    document = docx.Document()
    document.add_heading("Quarterly report", level=1)
    document.add_paragraph("Revenue grew across every region this quarter.")
    table = document.add_table(rows=2, cols=2)
    for row, values in enumerate([("Region", "Sales"), ("North", "412")]):
        for column, value in enumerate(values):
            table.cell(row, column).text = value
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_pptx(with_table: bool = True) -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Agenda"
    slide.placeholders[1].text = "First item\nSecond item"
    if with_table:
        second = prs.slides.add_slide(prs.slide_layouts[5])
        second.shapes.title.text = "Numbers"
        table = second.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
        table.cell(0, 0).text = "Item"
        table.cell(0, 1).text = "Owner"
        table.cell(1, 0).text = "Budget"
        table.cell(1, 1).text = "Nate"
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def test_docx_paragraphs_and_table_render_as_markdown():
    doc = extract_docx(make_docx())
    assert "# Quarterly report" in doc.markdown
    assert "Revenue grew across every region this quarter." in doc.markdown
    assert "| Region | Sales |" in doc.markdown
    assert "| North | 412 |" in doc.markdown
    assert doc.page_results == [PageResult(1, "python-docx", len(doc.markdown), None)]
    assert doc.pages_total == 1


def test_docx_keeps_paragraph_and_table_order():
    markdown = extract_docx(make_docx()).markdown
    assert markdown.index("Revenue grew") < markdown.index("| Region | Sales |")


def test_docx_falls_back_to_mammoth_when_python_docx_fails(monkeypatch):
    data = make_docx()

    def boom(*args, **kwargs):
        raise RuntimeError("bad xml")

    monkeypatch.setattr("app.extract.office.docx.Document", boom)
    doc = extract_docx(data)
    assert "Quarterly report" in doc.markdown
    assert doc.page_results[0].engine == "mammoth"


def test_corrupt_docx_raises_extractor_error():
    with pytest.raises(ExtractorError):
        extract_docx(b"PK\x03\x04 broken")


def test_docx_without_text_is_not_a_success():
    empty = io.BytesIO()
    docx.Document().save(empty)
    doc = extract_docx(empty.getvalue())
    assert doc.all_pages_extracted is False
    assert doc.page_results[0].error == "no text extracted"


def test_pptx_slides_become_sections_with_tables():
    doc = extract_pptx(make_pptx())
    assert "## Slide 1" in doc.markdown
    assert "Agenda" in doc.markdown
    assert "First item" in doc.markdown
    assert "| Item | Owner |" in doc.markdown
    assert "| Budget | Nate |" in doc.markdown
    assert doc.page_results == [PageResult(1, "python-pptx", len(doc.markdown), None)]


def test_pptx_without_text_is_not_a_success():
    empty = io.BytesIO()
    Presentation().save(empty)
    doc = extract_pptx(empty.getvalue())
    assert doc.all_pages_extracted is False
    assert doc.page_results[0].error == "no text extracted"


def test_corrupt_pptx_raises_extractor_error():
    with pytest.raises(ExtractorError):
        extract_pptx(b"PK\x03\x04 nope")


def test_table_cells_escape_pipes():
    document = docx.Document()
    table = document.add_table(rows=2, cols=1)
    table.cell(0, 0).text = "header"
    table.cell(1, 0).text = "a|b"
    buffer = io.BytesIO()
    document.save(buffer)
    assert "a\\|b" in extract_docx(buffer.getvalue()).markdown
