"""HTML file extractor.

Main-content extraction with trafilatura; falls back to scraping visible text
when trafilatura finds nothing.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

import trafilatura

from app.extract.base import ExtractedDoc, PageResult
from app.markdown.tables import html_tables_to_markdown


def _decode(data: bytes) -> str:
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


class _VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip > 0:
            self._skip -= 1

    def handle_data(self, data):
        if self._skip == 0:
            self._parts.append(data)


def _visible_text(text: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(text)
    parser.close()
    return re.sub(r"\s+", " ", " ".join(parser._parts)).strip()


def extract_html(data: bytes) -> ExtractedDoc:
    text = _decode(data)
    markdown = trafilatura.extract(
        text,
        output_format="markdown",
        include_tables=True,
        include_comments=False,
        include_links=False,
    )
    engine = "trafilatura"
    if not markdown or not markdown.strip():
        markdown = trafilatura.extract(
            text,
            output_format="markdown",
            include_tables=True,
            include_comments=False,
            include_links=False,
            favor_recall=True,
        )
    if not markdown or not markdown.strip():
        markdown = _visible_text(text)
        engine = "html-fallback"
    markdown = html_tables_to_markdown(markdown).strip()
    if not markdown:
        return ExtractedDoc(
            markdown="",
            engine="trafilatura",
            page_results=[PageResult(1, "failed", 0, "no content extracted")],
        )
    return ExtractedDoc(
        markdown=markdown,
        engine=engine,
        page_results=[PageResult(1, engine, len(markdown), None)],
    )
