"""Content sniffing.

Magic bytes decide the type whenever they are recognisable; the filename
extension is only consulted when they are not, so a DOCX named `.pdf` is still
a DOCX (REQUIREMENTS.md FR2).
"""

from __future__ import annotations

import io
import zipfile
from enum import StrEnum
from pathlib import Path

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
BOM = b"\xef\xbb\xbf"


class DocumentType(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    PPTX = "pptx"
    LEGACY_OFFICE = "legacy-office"
    HTML = "html"
    IMAGE = "image"
    TEXT = "txt"
    MARKDOWN = "md"
    CSV = "csv"
    UNKNOWN = "unknown"


_EXTENSION_TYPES: dict[str, DocumentType] = {
    ".pdf": DocumentType.PDF,
    ".docx": DocumentType.DOCX,
    ".pptx": DocumentType.PPTX,
    ".ppt": DocumentType.LEGACY_OFFICE,
    ".doc": DocumentType.LEGACY_OFFICE,
    ".xls": DocumentType.LEGACY_OFFICE,
    ".html": DocumentType.HTML,
    ".htm": DocumentType.HTML,
    ".jpg": DocumentType.IMAGE,
    ".jpeg": DocumentType.IMAGE,
    ".png": DocumentType.IMAGE,
    ".webp": DocumentType.IMAGE,
    ".gif": DocumentType.IMAGE,
    ".tif": DocumentType.IMAGE,
    ".tiff": DocumentType.IMAGE,
    ".bmp": DocumentType.IMAGE,
    ".md": DocumentType.MARKDOWN,
    ".markdown": DocumentType.MARKDOWN,
    ".csv": DocumentType.CSV,
    ".txt": DocumentType.TEXT,
}


def sniff_magic(data: bytes) -> DocumentType | None:
    """Return a type provable from the bytes, or None when they prove nothing."""
    head = data[:1024]
    if head.startswith(b"%PDF-"):
        return DocumentType.PDF
    if _looks_like_image(head):
        return DocumentType.IMAGE
    if head.startswith(b"PK\x03\x04"):
        return _sniff_ooxml(data)
    if head.startswith(OLE_MAGIC):
        return DocumentType.LEGACY_OFFICE
    if _looks_like_html(head):
        return DocumentType.HTML
    return None


def detect_type(data: bytes, filename: str | None) -> DocumentType:
    sniffed = sniff_magic(data)
    if sniffed is not None:
        return sniffed
    if filename:
        by_extension = _EXTENSION_TYPES.get(Path(filename).suffix.lower())
        if by_extension is not None:
            return by_extension
    if _is_utf8_text(data):
        return DocumentType.TEXT
    return DocumentType.UNKNOWN


def _looks_like_image(head: bytes) -> bool:
    """Raster formats Pillow can turn into the JPEG Parse wants."""
    if head.startswith(b"\xff\xd8\xff"):  # JPEG
        return True
    if head.startswith(b"\x89PNG\r\n\x1a\n"):  # PNG
        return True
    if head.startswith((b"GIF87a", b"GIF89a")):
        return True
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return True
    if head.startswith((b"II*\x00", b"MM\x00*")):  # TIFF
        return True
    if head.startswith(b"BM"):  # BMP
        return True
    return False


def _sniff_ooxml(data: bytes) -> DocumentType | None:
    """Tell a DOCX from a PPTX by the main part each package declares."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            content_types = package.read("[Content_Types].xml").lower()
    except (KeyError, zipfile.BadZipFile, OSError):
        return None
    if b"wordprocessingml" in content_types:
        return DocumentType.DOCX
    if b"presentationml" in content_types:
        return DocumentType.PPTX
    return None


def _looks_like_html(head: bytes) -> bool:
    prefix = head.removeprefix(BOM).lstrip().lower()
    return prefix.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def _is_utf8_text(data: bytes) -> bool:
    if not data:
        return False
    try:
        data.removeprefix(BOM).decode("utf-8")
    except UnicodeDecodeError:
        return False
    return b"\x00" not in data
