import io
import zipfile

from app.detect import DocumentType, detect_type, sniff_magic

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Override PartName="/{part}" ContentType="application/vnd.openxmlformats-'
    'officedocument.{ns}.{kind}.main+xml"/></Types>'
)


def _ooxml(part: str, ns: str, kind: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("[Content_Types].xml", _CONTENT_TYPES.format(part=part, ns=ns, kind=kind))
        package.writestr(part, "<x/>")
    return buffer.getvalue()


def _docx_bytes() -> bytes:
    return _ooxml("word/document.xml", "wordprocessingml", "document")


def _pptx_bytes() -> bytes:
    return _ooxml("ppt/presentation.xml", "presentationml", "presentation")


def test_pdf_magic_beats_wrong_extension():
    assert detect_type(b"%PDF-1.7\n\x00\xff", "notes.txt") is DocumentType.PDF


def test_docx_bytes_named_pdf_are_still_docx():
    assert detect_type(_docx_bytes(), "report.pdf") is DocumentType.DOCX


def test_docx_from_ooxml_container():
    assert detect_type(_docx_bytes(), None) is DocumentType.DOCX


def test_pptx_from_ooxml_container():
    assert detect_type(_pptx_bytes(), None) is DocumentType.PPTX


def test_legacy_office_is_detected():
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
    assert detect_type(data, "deck.ppt") is DocumentType.LEGACY_OFFICE


def test_jpeg_magic():
    assert sniff_magic(b"\xff\xd8\xff\xe0\x00\x10JFIF") is DocumentType.JPEG


def test_html_sniff_and_extension_fallback():
    assert detect_type(b"<!DOCTYPE html><html><body>x</body></html>", None) is DocumentType.HTML
    assert detect_type(b"# Title\n\ntext", "notes.md") is DocumentType.MARKDOWN
    assert detect_type(b"a,b\n1,2\n", "rows.csv") is DocumentType.CSV
    assert detect_type(b"plain words", "notes.txt") is DocumentType.TEXT


def test_unsuffixed_utf8_is_text():
    assert detect_type("héllo".encode(), None) is DocumentType.TEXT


def test_binary_garbage_is_unknown():
    assert detect_type(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, "shot.png") is DocumentType.UNKNOWN


def test_empty_body_is_unknown():
    assert detect_type(b"", None) is DocumentType.UNKNOWN


def test_truncated_zip_does_not_raise():
    assert detect_type(b"PK\x03\x04 truncated", "x.docx") is DocumentType.DOCX
