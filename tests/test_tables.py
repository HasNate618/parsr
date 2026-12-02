from app.markdown.tables import html_tables_to_markdown


def test_simple_table_becomes_pipe_table():
    md = html_tables_to_markdown("<table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>2</td></tr></table>")
    assert md == "| a | b |\n| --- | --- |\n| 1 | 2 |"


def test_colspan_is_flattened_and_entities_decoded():
    md = html_tables_to_markdown("<table><tr><th colspan='2'>Head</th></tr><tr><td>a&amp;b</td><td>c</td></tr></table>")
    assert md.splitlines()[0] == "| Head |  |"
    assert "a&b" in md


def test_pipes_are_escaped_and_inline_tags_become_markdown():
    md = html_tables_to_markdown("<table><tr><th>x</th></tr><tr><td>a|b <b>bold</b><br>next</td></tr></table>")
    assert "a\\|b **bold** next" in md


def test_conversion_is_idempotent_and_leaves_plain_text_alone():
    once = html_tables_to_markdown("<table><tr><th>a</th></tr><tr><td>1</td></tr></table>")
    assert html_tables_to_markdown(once) == once
    assert html_tables_to_markdown("just text") == "just text"


def test_no_raw_table_tag_survives():
    out = html_tables_to_markdown("<p>x</p><table><tr><td>1</td></tr></table>")
    assert "<table" not in out.lower()
