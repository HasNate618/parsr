# docparse — Design

Implements `REQUIREMENTS.md`. Reads that document as the spec; this one records
the decisions the spec left open.

## Approach

Port and refactor, not rewrite. The existing `pdf-parse` service
(`nixos-config-public/compose/pdf-parse/server.py`, 656 lines) already solves
the hard parts for PDFs: per-page Cohere Parse calls on base64 JPEGs, PyMuPDF
fallback, a global semaphore, retry/backoff, a JSON-per-job store, an
HTML→GFM table converter, and the dashboard UI. The work is splitting that
into modules with one uniform extractor contract, then adding the local
extractors.

## Decisions

| Question | Decision | Why |
|---|---|---|
| Legacy `.ppt` | Not supported; `415` with "convert to .pptx" | Parse takes rendered images and §11 forbids LibreOffice, so FR3 as written is unimplementable. Sniffing still recognises OLE so the error is specific rather than "unknown type". |
| DOCX | `mammoth` markdown converter, `python-docx` fallback | Mammoth emits GFM tables directly (§14). Fallback keeps simple text-only DOCX working if mammoth chokes. |
| Page markers | On by default, `PAGE_MARKERS=0` switches to `---` rules | §6 requires the toggle and a default of on. |
| Package name | `docparse`; container stays `pdf-parse` | §10 says existing consumers keep the Docker hostname. |
| Images | JPEG only (PNG/WebP → 415) | §3 scope table. Widening later is additive. |
| `POST /api/upload` | Retired; the UI posts to `POST /parse` | §5 defines `/parse` as the upload path. Only `PUT /process` is contractual. |
| Fallback page `error` | Holds the error that triggered the fallback | Matches the §5 example, where a `pymupdf` page still carries `"ReadTimeout"`. The old code nulled it. |
| Job execution | `asyncio` task on uvicorn's loop | The old thread-per-job created a new event loop each time, which leaks and breaks semaphores shared across jobs. |
| Interrupted jobs | On startup, `processing` → `failed: "interrupted by restart"` | §7 durability, without inventing a resumable queue. |
| CSV | Parsed into a GFM pipe table | §6 output rules; passthrough would emit non-markdown. |
| Rate limit | Sliding 60s window, `PARSE_RPM=500` | §7 states the limit as a requirement, not just a concurrency cap. |

## Modules

```
app/
  config.py        Settings (pydantic-settings) — §9 vars + PARSE_PAGE_TIMEOUT, PAGE_MARKERS, PARSE_RPM
  detect.py        magic bytes → DocumentType, extension as tiebreak only
  jobs.py          JobStore: atomic JSON, content.md, newest-first list, restart recovery
  cohere.py        ParseClient: pooled client, global semaphore, rpm window, FR8 retry
  extract/base.py  PageResult, ExtractedDoc, UnsupportedType, TooManyPages, ExtractorError
  extract/pdf.py   render → per-page Parse → PyMuPDF → failed
  extract/images.py, office.py, htmlfile.py, text.py
  extract/dispatch.py  DocumentType → extractor
  markdown/tables.py   HTML tables → GFM (colspan-aware, idempotent)
  markdown/pages.py    page marker rendering per PAGE_MARKERS
  api/process.py   PUT /process, POST /parse, /api/jobs*, /health
  api/ui.py        /, /job/{id}, /ui.js
  main.py          app factory + lifespan
```

Extractors return `ExtractedDoc(markdown, engine, page_results)`; nothing
format-specific leaks upward. Non-paginated types report `pages_total: 1` and
one entry naming their engine, per §5.

## Failure behaviour

| Condition | Result |
|---|---|
| Empty body | 400 |
| Magic bytes unsupported (or OLE `.ppt`) | 415 with the reason |
| PDF over `MAX_PAGES` | 413 before any rendering |
| Every route for a page exhausted | page `engine: "failed"`, `all_pages_extracted: false`, doc still 200 |
| Parse returns empty for a page, PyMuPDF yields text | `pymupdf`, error = trigger |
| Corrupt PDF / extractor crash | 500 with a message, job marked failed |
| Transient Parse failure | retried per FR8; document succeeds if retries recover |

## Security

`CO_API_KEY` from env only, never logged (redaction filter), never in
`/health`. Filenames sanitised for `Content-Disposition` and also emitted as
RFC 5987 `filename*` for non-ASCII. Container runs as uid 1000. Job dirs
`0700`.
