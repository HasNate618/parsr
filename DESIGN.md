# parsr — Design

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
| DOCX | `python-docx` first, `mammoth` fallback | Measured: mammoth's markdown writer flattens tables into bare paragraphs (`Region\n\nSales\n\n412`), which fails acceptance criterion 4. python-docx walks the body in document order, so paragraph/table order survives; mammoth stays as the fallback for styling when that walk fails. |
| Page markers | On by default, `PAGE_MARKERS=0` switches to `---` rules | §6 requires the toggle and a default of on. |
| Name | `parsr` everywhere a person sees it; container stays `pdf-parse` | §10 says existing consumers keep the Docker hostname. |
| Images | Any raster Pillow reads (JPEG, PNG, WebP, GIF, TIFF, BMP) is re-encoded to JPEG before Parse | Parse takes a JPEG data URL, and refusing a pasted PNG was a papercut with no upside. `§3`'s "JPEG" stays true of what reaches Cohere. |
| `POST /api/upload` | Retired; the UI posts to `POST /parse` | §5 defines `/parse` as the upload path. Only `PUT /process` is contractual. |
| Fallback page `error` | Holds the error that triggered the fallback | Matches the §5 example, where a `pymupdf` page still carries `"ReadTimeout"`. The old code nulled it. |
| Job execution | `asyncio` task on uvicorn's loop | The old thread-per-job created a new event loop each time, which leaks and breaks semaphores shared across jobs. |
| Interrupted jobs | On startup, `processing` → `failed: "interrupted by restart"` | §7 durability, without inventing a resumable queue. |
| CSV | Parsed into a GFM pipe table | §6 output rules; passthrough would emit non-markdown. |
| Rate limit | Sliding 60s window, `PARSE_RPM=500` | §7 states the limit as a requirement, not just a concurrency cap. |
| UI | "Proof", dark: job rail + typeset document sheet | The old dashboard (near-black, blue accent, identical rounded cards, gradient wash) is the generic generated look. The subject is documents, so the UI borrows from proof pages: a real text face for the extract, page numbers and the reading engine set in the outer margin. |
| Fonts | Self-hosted woff2 (`scripts/fetch_fonts.sh`) | Homelab boxes lose internet; a CDN font link would silently degrade the design. |
| Audio | Cohere Transcribe 2, engine `cohere-transcribe` | The whisper service it replaces is gone; Transcribe 2 gives word-level timestamps, auto language detection, and verbatim/clean modes on one endpoint. |
| Audio conversion | ffmpeg, added to the image | Cohere takes flac/mp3/mpeg/mpga/ogg/wav up to 25 MB. m4a, aac, opus, wma, aiff and oversized files go through ffmpeg: 16 kHz mono WAV first, then MP3 64k, then 32k, until the result fits. Recording longer than about 100 minutes fails with a clear message rather than silently truncating. |
| Audio output formats | chosen at upload, before the request | The panel offers plain text, timestamped markdown (paragraphs stamped `[HH:MM:SS]` after pauses over 2 s), SRT and VTT (cues split on pauses over 0.7 s, capped at 12 words or 7 s). `PUT /process` has no form fields, so it always gets plain text. |

## Modules

```
app/
  config.py        Settings (pydantic-settings) — §9 vars + PARSE_PAGE_TIMEOUT, PAGE_MARKERS, PARSE_RPM
  detect.py        magic bytes → DocumentType, extension as tiebreak only
  jobs.py          JobStore: atomic JSON, content.md, newest-first list, restart recovery
  cohere.py        ParseClient + TranscribeClient: pooled clients, semaphore, rpm window, FR8 retry
  extract/base.py  PageResult, ExtractedDoc, UnsupportedType, TooManyPages, ExtractorError
  extract/pdf.py   render → per-page Parse → PyMuPDF → failed
  extract/images.py, office.py, htmlfile.py, text.py
  extract/audio.py    Cohere Transcribe 2; ffmpeg conversion; text/md/srt/vtt rendering
  extract/dispatch.py  DocumentType → extractor
  markdown/tables.py   HTML tables → GFM (colspan-aware, idempotent)
  markdown/pages.py    page marker rendering per PAGE_MARKERS
  api/process.py   PUT /process, POST /parse, /api/jobs*, /health
  api/ui.py        /, /job/{id}, /ui.js
  main.py          app factory + lifespan
```

`cohere.py` holds two clients: `ParseClient` (one call per page image) and
`TranscribeClient` (one multipart call per recording). Both share the retry
and backoff helpers; the API key never appears in a message or log line.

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
| Audio over the request limit that ffmpeg cannot shrink under 25 MB | job fails: "recording is too long to transcribe in one request" |
| Transient Parse failure | retried per FR8; document succeeds if retries recover |

## Frontend

A dark, quiet desk with the extracted document as a sheet on it. No cards, no
status pills, no gradients: hierarchy comes from one hairline rule system, a
single accent used only for the active job and focus, and the document's own
typography.

| Token | Value |
|---|---|
| desk | `#0F1113` |
| sheet | `#16191D` |
| sheet-raised (active row) | `#1C2025` |
| ink | `#E7E5E0` |
| ink-dim | `#9298A1` |
| rule | `#24282E` |
| accent (registration cyan) | `#37B0C4` |
| fail | `#CB5A4E` |

Type: **Archivo** for chrome, **Newsreader** for document text at 17px/1.62 and
a 68-character measure. Both self-hosted.

Layout: 56px header with the wordmark only; a 264px job rail; the document
sheet fills the rest and scrolls on its own. The rail's top is one bordered,
fully clickable upload control (icon plus "Upload file"); the whole page accepts
a drop and the whole page accepts a paste. Each job row carries its state and
timestamp. Page breaks render as a hairline across the measure with the page
number, and the engine that read that page, set in the outer margin.

Each row carries a `×` that appears on hover or keyboard focus (always dimly
visible where there is no pointer), and the open document has a Delete beside
Download; `x` acts on the focused row. Deletion is immediate, with no
confirmation and no undo — the store removes the directory, so the status and
the markdown go together. A running job is cancelled before its directory is
removed, and the handler waits for that cancellation to land, otherwise the
task's own failure write would recreate the directory it just lost.

Under 900px the rail and the sheet become alternating screens (`data-view` on
`body`): the list, or the document with *Back to documents*. The folio moves
inline.

Behaviour: the rail polls `/api/jobs` every 2s only while something is
processing. Selecting a job fetches `/content` into the sheet and pushes
`/job/{id}` via `history.pushState`. Keyboard: `j`/`k` step through the list
when it has focus and scroll the page otherwise, `h`/`l` move between the two,
`u` opens the file picker, `c`/`d` copy and download, `g`/`G` jump, `q` closes,
`?` lists the rest. Focus lands on the job button after an upload, and on the
Copy control rather than the whole pane. A processing job shows a centred state
with pulsing dots and a sweeping rule, mirrored by a sweep along the bottom of
its rail row. Uploads post to `/parse`. Copy uses the
Clipboard API and falls back to a hidden textarea with `execCommand` because
`http://parse.home.lab` is not a secure context. `marked` is vendored and the renderer drops
raw HTML (Parse can emit HTML), so nothing on the page comes from a CDN. Math
is shown literally as `$...$` — no third-party script is loaded at runtime.

## Security

`CO_API_KEY` from env only, never logged (redaction filter), never in
`/health`. Filenames sanitised for `Content-Disposition` and also emitted as
RFC 5987 `filename*` for non-ASCII. Container runs as uid 1000. Job dirs
`0700`.
