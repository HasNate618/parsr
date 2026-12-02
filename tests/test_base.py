import pytest

from app.extract.base import ExtractedDoc, ExtractorError, PageResult, TooManyPages, UnsupportedType


def test_metadata_has_exactly_the_contract_keys():
    doc = ExtractedDoc("md", "parse", [PageResult(1, "parse", 3)])
    meta = doc.metadata("notes.pdf", 41.2)
    assert set(meta) == {
        "source", "engine", "elapsed_seconds", "pages_total",
        "pages_parse", "pages_pymupdf", "all_pages_extracted", "page_results",
    }
    assert meta["source"] == "notes.pdf"
    assert meta["engine"] == "parse"
    assert meta["elapsed_seconds"] == 41.2


def test_pages_are_counted_per_engine():
    doc = ExtractedDoc("md", "parse", [
        PageResult(1, "parse", 10),
        PageResult(2, "pymupdf", 5, "ReadTimeout"),
        PageResult(3, "parse", 8),
    ])
    meta = doc.metadata("x.pdf", 1.0)
    assert (meta["pages_total"], meta["pages_parse"], meta["pages_pymupdf"]) == (3, 2, 1)


def test_a_failed_page_clears_all_pages_extracted():
    doc = ExtractedDoc("md", "parse", [PageResult(1, "failed", 0, "ReadTimeout")])
    assert doc.all_pages_extracted is False
    assert doc.metadata("x.pdf", 1.0)["all_pages_extracted"] is False


def test_a_fallback_page_still_counts_as_extracted():
    doc = ExtractedDoc("md", "parse", [PageResult(1, "pymupdf", 5, "ReadTimeout")])
    assert doc.all_pages_extracted is True


def test_page_results_are_plain_dicts():
    doc = ExtractedDoc("md", "parse", [PageResult(1, "parse", 3, None)])
    assert doc.metadata("x.pdf", 1.0)["page_results"] == [
        {"page": 1, "engine": "parse", "chars": 3, "error": None}
    ]


def test_empty_results_are_vacuously_complete():
    doc = ExtractedDoc("", "text", [])
    assert doc.all_pages_extracted is True and doc.pages_total == 0


def test_too_many_pages_carries_both_numbers():
    err = TooManyPages(pages=250, max_pages=200)
    assert (err.pages, err.max_pages) == (250, 200)
    assert "250" in str(err) and "200" in str(err)


def test_error_types_are_distinct_and_catchable():
    for exc in (UnsupportedType("x"), TooManyPages(1, 1), ExtractorError("y")):
        with pytest.raises(type(exc)):
            raise exc
    assert not issubclass(TooManyPages, ValueError) and not issubclass(ExtractorError, ValueError)
