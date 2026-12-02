"""Render extracted pages as markdown.

Empty pages are dropped (they still consume their original 1-based number).
Markers are HTML comments keyed by the page's original position; without
markers, pages are joined with a horizontal rule.
"""

from collections.abc import Sequence


def render_pages(pages: Sequence[str], markers: bool) -> str:
    entries = []
    for idx, page in enumerate(pages, start=1):
        text = page.strip()
        if not text:
            continue
        entries.append((idx, text))
    if not entries:
        return ""
    if markers:
        return "\n\n".join(f"<!-- page {idx} -->\n\n{text}" for idx, text in entries)
    return "\n\n---\n\n".join(text for _, text in entries)
