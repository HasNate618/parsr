"""HTML tables -> GFM pipe tables.

Ported from the reference converter in the pdf-parse server ("Markdown cleanup").
Idempotent — returns text unchanged when no tables are present.
"""

import html
import re

# The tag name must end at `>` or whitespace, otherwise `<br>` matches the
# bold pattern and gets replaced with `**`.
_INLINE_MD = [
    (re.compile(r'</?(?:b|strong)(?:\s[^>]*)?>', re.I), '**'),
    (re.compile(r'</?(?:i|em)(?:\s[^>]*)?>', re.I), '*'),
    (re.compile(r'</?code(?:\s[^>]*)?>', re.I), '`'),
]
_BR_RE = re.compile(r'<br\s*/?>', re.I)
_TAG_RE = re.compile(r'<[^>]+>')


def _cell_text(raw: str) -> str:
    """HTML cell fragment -> single-line markdown text."""
    t = raw
    for pat, rep in _INLINE_MD:
        t = pat.sub(rep, t)
    t = _BR_RE.sub(' ', t)
    t = _TAG_RE.sub('', t)
    t = html.unescape(t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t.replace('|', r'\|')


def html_tables_to_markdown(text: str) -> str:
    """Convert HTML tables to GFM pipe tables. Idempotent — returns text
    unchanged when no tables are present."""
    if '<table' not in text.lower():
        return text

    def conv(m):
        rows = []
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', m.group(0), re.S | re.I):
            cells = []
            for c in re.finditer(r'<t[hd]([^>]*)>(.*?)</t[hd]>', tr, re.S | re.I):
                span_m = re.search(r'colspan\s*=\s*"?([0-9]+)', c.group(1), re.I)
                cells.append(_cell_text(c.group(2)))
                if span_m:
                    cells.extend([''] * (int(span_m.group(1)) - 1))
            if cells:
                rows.append(cells)
        if not rows:
            return ''
        width = max(len(r) for r in rows)
        rows = [r + [''] * (width - len(r)) for r in rows]
        out = ['| ' + ' | '.join(rows[0]) + ' |',
               '| ' + ' | '.join(['---'] * width) + ' |']
        out += ['| ' + ' | '.join(r) + ' |' for r in rows[1:]]
        return '\n'.join(out)

    return re.sub(r'<table[^>]*>.*?</table>', conv, text, flags=re.S | re.I)
