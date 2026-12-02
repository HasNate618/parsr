from app.markdown.pages import render_pages


def test_markers_on_by_default_are_html_comments():
    md = render_pages(["one", "two"], markers=True)
    assert md == "<!-- page 1 -->\n\none\n\n<!-- page 2 -->\n\ntwo"


def test_markers_off_use_horizontal_rules():
    md = render_pages(["one", "two"], markers=False)
    assert "<!-- page" not in md and "---" in md


def test_empty_pages_are_skipped_without_leaving_stray_markers():
    assert render_pages(["one", ""], markers=True) == "<!-- page 1 -->\n\none"


def test_single_page_has_no_rule_between():
    assert render_pages(["only"], markers=False) == "only"
