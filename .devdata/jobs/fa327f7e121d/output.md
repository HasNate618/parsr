# Parsing notes

The service reads PDFs page by page through Cohere Parse, then falls back to PyMuPDF for any page Parse cannot handle.

- Page markers are HTML comments, so they never render as text
- Tables come out as GFM pipe tables
- Failures live in metadata, never in the page content

## What the fallback keeps

Flat text, headings as plain lines, and no table structure. That is the trade: a page with a table loses its grid when PyMuPDF reads it, which is why the folio in the margin names the engine for each page.
