"""Shared extraction result types.

Extractors return ExtractedDoc(markdown, engine, page_results); nothing
format-specific leaks upward.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PageResult:
    page: int
    engine: str
    chars: int
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ExtractedDoc:
    markdown: str
    engine: str
    page_results: list[PageResult]

    @property
    def pages_total(self) -> int:
        return len(self.page_results)

    @property
    def pages_parse(self) -> int:
        return sum(1 for p in self.page_results if p.engine == "parse")

    @property
    def pages_pymupdf(self) -> int:
        return sum(1 for p in self.page_results if p.engine == "pymupdf")

    @property
    def all_pages_extracted(self) -> bool:
        return all(p.engine != "failed" for p in self.page_results)

    def metadata(self, source: str, elapsed_seconds: float) -> dict:
        return {
            "source": source,
            "engine": self.engine,
            "elapsed_seconds": elapsed_seconds,
            "pages_total": self.pages_total,
            "pages_parse": self.pages_parse,
            "pages_pymupdf": self.pages_pymupdf,
            "all_pages_extracted": self.all_pages_extracted,
            "page_results": [
                {"page": p.page, "engine": p.engine, "chars": p.chars, "error": p.error}
                for p in self.page_results
            ],
        }


class UnsupportedType(Exception):
    """The document type is not supported by the extractor."""


class TooManyPages(Exception):
    def __init__(self, pages: int, max_pages: int) -> None:
        self.pages = pages
        self.max_pages = max_pages
        super().__init__(f"document has {pages} pages, exceeding the limit of {max_pages}")


class ExtractorError(Exception):
    """An extractor crashed or failed to produce output."""
