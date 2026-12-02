import fitz
import pytest

from app.extract.base import ExtractedDoc, PageResult, TooManyPages, ExtractorError
from app.extract.pdf import extract_pdf
from app.config import Settings


def make_pdf(pages: int, text: str | None = "page text") -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        if text is not None:
            page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


class FakeParse:
    def __init__(self, reply="page text", fail_on=(), always_fail=False, error=None):
        self.reply = reply
        self.fail_on = set(fail_on)
        self.always_fail = always_fail
        self.error = error or RuntimeError("boom")
        self.calls = 0

    async def parse_image(self, image, mime="image/jpeg"):
        self.calls += 1
        if self.always_fail or self.calls in self.fail_on:
            raise self.error
        return self.reply


@pytest.fixture
def settings():
    return Settings(
        co_api_key="k",
        per_doc_parallelism=1,
        max_pages=200,
        page_markers=True,
    )


async def test_all_pages_parsed(settings):
    doc = await extract_pdf(make_pdf(3), settings, FakeParse(reply="page text"))
    assert doc.pages_total == 3
    assert doc.pages_parse == 3
    assert doc.all_pages_extracted is True
    assert doc.engine == "parse"
    assert doc.page_results[0] == PageResult(1, "parse", len("page text"), None)
    assert "<!-- page 1 -->" in doc.markdown


async def test_parse_failure_falls_back_to_pymupdf_and_keeps_the_trigger(settings):
    doc = await extract_pdf(make_pdf(2), settings, FakeParse(fail_on={2}, error=TimeoutError("t")))
    page2 = doc.page_results[1]
    assert (page2.engine, page2.error) == ("pymupdf", "TimeoutError")
    assert page2.chars > 0
    assert doc.all_pages_extracted is True


async def test_empty_parse_output_falls_back_to_pymupdf(settings):
    doc = await extract_pdf(make_pdf(1), settings, FakeParse(reply="   "))
    assert doc.page_results[0].engine == "pymupdf"
    assert doc.page_results[0].error == "empty response"


async def test_page_with_no_text_anywhere_is_failed(settings):
    doc = await extract_pdf(make_pdf(2, text=None), settings, FakeParse(always_fail=True))
    assert [p.engine for p in doc.page_results] == ["failed", "failed"]
    assert all(p.chars == 0 for p in doc.page_results)
    assert doc.all_pages_extracted is False


async def test_page_markers_off_uses_rules(settings):
    doc = await extract_pdf(make_pdf(2), settings.model_copy(update={"page_markers": False}), FakeParse())
    assert "<!-- page" not in doc.markdown
    assert "---" in doc.markdown


async def test_page_cap_raises_before_rendering(settings, monkeypatch):
    rendered = []
    monkeypatch.setattr("app.extract.pdf._render_pages", lambda doc, dpi=150: rendered.append(1) or [])
    with pytest.raises(TooManyPages):
        await extract_pdf(make_pdf(3), settings.model_copy(update={"max_pages": 2}), FakeParse())
    assert rendered == []


async def test_html_tables_in_parse_output_are_converted(settings):
    reply = "<table><tr><th>a</th></tr><tr><td>1</td></tr></table>"
    doc = await extract_pdf(make_pdf(1), settings, FakeParse(reply=reply))
    assert "<table" not in doc.markdown.lower()
    assert "| a |" in doc.markdown


async def test_corrupt_pdf_raises_extractor_error(settings):
    with pytest.raises(ExtractorError):
        await extract_pdf(b"%PDF-1.7 not really", settings, FakeParse())


async def test_pages_are_ordered_even_with_parallelism(settings):
    doc = await extract_pdf(make_pdf(4), settings.model_copy(update={"per_doc_parallelism": 4}), FakeParse())
    assert [p.page for p in doc.page_results] == [1, 2, 3, 4]
