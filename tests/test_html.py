import trafilatura  # noqa: F401  (used by the module under test; keeps the dependency asserted)

from app.extract.base import PageResult
from app.extract.htmlfile import extract_html

ARTICLE = (
    b"<html><head><title>Report</title></head><body>"
    b"<nav>Cookie policy and site menu links</nav>"
    b"<article><h1>Real article body</h1>"
    b"<p>The first paragraph of the report describes the materials and methods used "
    b"by the research group across the full study period in considerable detail.</p>"
    b"<p>The second paragraph reports the measured outcomes and compares them with the "
    b"values published in the previous annual summary of the same programme.</p>"
    b"<p>The third paragraph discusses the limitations of the approach and lists the "
    b"follow-up measurements that the group intends to make next year.</p>"
    b"<table><tr><th>Region</th><th>Sales</th></tr><tr><td>North</td><td>412</td></tr></table>"
    b"</article><footer>Subscribe now for more</footer></body></html>"
)


def test_main_content_is_kept():
    doc = extract_html(ARTICLE)
    assert "Real article body" in doc.markdown
    assert "first paragraph" in doc.markdown


def test_boilerplate_is_dropped():
    doc = extract_html(ARTICLE)
    assert "Cookie policy" not in doc.markdown
    assert "Subscribe now" not in doc.markdown


def test_html_table_becomes_pipe_table():
    doc = extract_html(ARTICLE)
    assert "| Region | Sales |" in doc.markdown
    assert "<table" not in doc.markdown.lower()


def test_metadata_is_a_single_page_naming_the_engine():
    doc = extract_html(ARTICLE)
    assert doc.pages_total == 1
    assert doc.page_results[0].engine in {"trafilatura", "html-fallback"}
    assert doc.page_results[0] == PageResult(1, doc.page_results[0].engine, len(doc.markdown), None)


def test_js_shell_without_text_is_not_reported_as_success():
    doc = extract_html(b"<html><body><div id=app></div><script>render()</script></body></html>")
    assert doc.markdown == ""
    assert doc.all_pages_extracted is False
    assert doc.page_results[0].error == "no content extracted"


def test_fragment_with_only_one_paragraph_still_yields_text():
    doc = extract_html(b"<html><body><nav>Menu</nav><p>only</p></body></html>")
    assert "only" in doc.markdown


def test_undecodable_bytes_do_not_raise():
    doc = extract_html(b"<html><body><p>caf\xe9</p></body></html>")
    assert isinstance(doc.markdown, str)
