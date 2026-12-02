import pytest

from app.detect import DocumentType
from app.extract.base import ExtractorError, PageResult
from app.extract.text import extract_text


def test_txt_normalises_line_endings_and_trailing_newline():
    doc = extract_text(b"a\r\nb\r\n", DocumentType.TEXT)
    assert doc.markdown == "a\nb\n"
    assert doc.page_results == [PageResult(1, "text", len("a\nb\n"), None)]


def test_markdown_passes_through_unchanged():
    src = "# T\n\n|x|y|\n|-|-|\n|1|2|\n"
    doc = extract_text(src.encode(), DocumentType.MARKDOWN)
    assert doc.markdown == src
    assert doc.page_results[0].engine == "text"


def test_missing_trailing_newline_is_added():
    assert extract_text(b"just text", DocumentType.TEXT).markdown == "just text\n"


def test_bom_is_stripped():
    assert extract_text("\ufeffhello".encode(), DocumentType.TEXT).markdown == "hello\n"


def test_csv_becomes_gfm_table():
    doc = extract_text(b'name,qty\n"bolt, m6",4\n', DocumentType.CSV)
    assert doc.markdown == "| name | qty |\n| --- | --- |\n| bolt, m6 | 4 |"
    assert doc.page_results[0].engine == "csv"


def test_csv_with_pipes_escapes_cells():
    assert "a\\|b" in extract_text(b'x\n"a|b"\n', DocumentType.CSV).markdown


def test_csv_ragged_rows_are_padded():
    assert extract_text(b"a,b\n1\n", DocumentType.CSV).markdown == "| a | b |\n| --- | --- |\n| 1 |  |"


def test_undecodable_text_is_an_extractor_error():
    with pytest.raises(ExtractorError):
        extract_text(b"\xff\xfe\x00\x00", DocumentType.TEXT)


def test_whitespace_only_text_is_not_reported_as_success():
    doc = extract_text(b"   \n\n", DocumentType.TEXT)
    assert doc.markdown == ""
    assert doc.all_pages_extracted is False
    assert doc.page_results[0].error == "empty file"


def test_wrong_doc_type_is_an_extractor_error():
    with pytest.raises(ExtractorError):
        extract_text(b"x", DocumentType.PDF)
