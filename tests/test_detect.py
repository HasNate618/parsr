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


def test_image_magics_are_all_images():
    assert sniff_magic(b"\xff\xd8\xff\xe0\x00\x10JFIF") is DocumentType.IMAGE
    assert sniff_magic(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32) is DocumentType.IMAGE
    assert sniff_magic(b"GIF89a" + b"\x00" * 16) is DocumentType.IMAGE
    assert sniff_magic(b"RIFF\x24\x00\x00\x00WEBPVP8 ") is DocumentType.IMAGE
    assert sniff_magic(b"II*\x00" + b"\x00" * 16) is DocumentType.IMAGE
    assert sniff_magic(b"BM" + b"\x00" * 16) is DocumentType.IMAGE


def test_image_extensions_are_images():
    for name in ("shot.png", "pic.webp", "scan.tiff", "clip.gif", "art.bmp"):
        assert detect_type(b"not really an image", name) is DocumentType.IMAGE


def test_html_sniff_and_extension_fallback():
    assert detect_type(b"<!DOCTYPE html><html><body>x</body></html>", None) is DocumentType.HTML
    assert detect_type(b"# Title\n\ntext", "notes.md") is DocumentType.MARKDOWN
    assert detect_type(b"a,b\n1,2\n", "rows.csv") is DocumentType.CSV
    assert detect_type(b"plain words", "notes.txt") is DocumentType.TEXT


def test_unsuffixed_utf8_is_text():
    assert detect_type("héllo".encode(), None) is DocumentType.TEXT


def test_binary_garbage_is_unknown():
    assert detect_type(b"\x00\x01\x02\x03" + b"\xff" * 32, "blob.bin") is DocumentType.UNKNOWN


def test_empty_body_is_unknown():
    assert detect_type(b"", None) is DocumentType.UNKNOWN


def test_truncated_zip_does_not_raise():
    assert detect_type(b"PK\x03\x04 truncated", "x.docx") is DocumentType.DOCX


def _wav() -> bytes:
    return b"RIFF" + (100).to_bytes(4, "little") + b"WAVE" + b"fmt " + b"\x00" * 20


def _mp4(brand: bytes = b"M4A ") -> bytes:
    return b"\x00\x00\x00\x20" + b"ftyp" + brand + b"mp42" + b"\x00" * 16


def test_audio_magic_bytes():
    assert sniff_magic(_wav()) is DocumentType.AUDIO
    assert sniff_magic(b"fLaC" + b"\x00" * 16) is DocumentType.AUDIO
    assert sniff_magic(b"OggS" + b"\x00" * 16) is DocumentType.AUDIO
    assert sniff_magic(b"ID3\x04\x00" + b"\x00" * 16) is DocumentType.AUDIO
    assert sniff_magic(b"\xff\xfb\x90\x00" + b"\x00" * 16) is DocumentType.AUDIO
    assert sniff_magic(_mp4()) is DocumentType.AUDIO
    assert sniff_magic(b"FORM" + (8).to_bytes(4, "big") + b"AIFF" + b"\x00" * 8) is DocumentType.AUDIO
    assert sniff_magic(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11" + b"\x00" * 16) is DocumentType.AUDIO
    assert sniff_magic(b"\x1a\x45\xdf\xa3" + b"\x00" * 16) is DocumentType.AUDIO


def test_audio_extension_fallback():
    for name in ("song.m4a", "voice.aac", "take.opus", "mix.wma", "demo.aiff", "live.m4b", "clip.webm", "film.mkv"):
        assert detect_type(b"not magic bytes at all", name) is DocumentType.AUDIO


def test_jpeg_is_not_mistaken_for_audio():
    assert sniff_magic(b"\xff\xd8\xff\xe0" + b"\x00" * 16) is DocumentType.IMAGE


def test_short_files_do_not_crash_the_sniffer():
    assert sniff_magic(b"RIFF") is None
    assert sniff_magic(b"") is None
