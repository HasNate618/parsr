# Document Parser — Requirements

A single service that converts common documents into clean, AI-readable
markdown. One HTTP contract for every file type, for RAG ingestion and
agent consumption.

Status: pre-implementation spec. Develop standalone; hand the repo back for
homelab wiring (section 10).

---

## 1. Purpose

Provide one endpoint that turns a document of any supported type into
markdown plus structured extraction metadata, so agents and RAG pipelines
never need per-format handling.

## 2. Background

Today a service called `pdf-parse` handles PDFs only, via Cohere Parse v5.1.
Campus and Open WebUI already call it at `pdf-parse:8000` with
`PUT /process`. This project generalises that service to more file types
while keeping the same request/response contract, so existing consumers
keep working unchanged.

## 3. Scope

### In scope (v1)
| Type | Extractor |
|---|---|
| PDF | Cohere Parse v5.1, per-page PyMuPDF fallback |
| PPT (legacy) | Cohere Parse v5.1 |
| JPEG | Cohere Parse v5.1 |
| HTML file | trafilatura (main-content extraction) |
| DOCX | python-docx or mammoth |
| PPTX | python-pptx |
| TXT / MD / CSV | normalise / passthrough |
| Audio (wav, mp3, flac, ogg, m4a, aac, opus, wma, aiff, ...) | Cohere Transcribe 2; ffmpeg converts anything the API does not take as-is |

### Out of scope (v1)
- URL fetching / web crawling (explicitly excluded — no `{"url": ...}` input)
- JS-rendered or bot-walled pages
- Video (audio is covered by Cohere Transcribe; video frames and streams are not)
- Image understanding beyond Parse (photos want OCR/VLM; deferred)
- Local OCR stack (scanned PDFs are covered by Cohere Parse + PyMuPDF fallback)

## 4. Functional requirements

- FR1 Accept uploads two ways: raw bytes via `PUT /process`, and multipart
  file via `POST /parse`.
- FR2 Detect type by content sniffing (magic bytes where possible), falling
  back to extension. Never trust the extension alone.
- FR3 Dispatch to the correct extractor from section 3.
- FR4 Return markdown plus a stable metadata object (section 5).
- FR5 For PDFs, report per-page status: which engine handled each page
  (`parse` | `pymupdf` | `failed`), chars, and error if any.
- FR6 Convert Cohere Parse's HTML tables into GFM pipe tables so output is
  genuine markdown. (colspan-aware, entity-decoding, pipe-escaping, idempotent.)
- FR7 Enforce a 200-page maximum for PDFs; return 413 above it.
- FR8 Retry transient Cohere failures (DNS, timeouts, 429, 5xx) with
  exponential backoff. Do NOT retry permanent 4xx (400/401/403/413/422).
  Honour `Retry-After` on 429.
- FR9 For UI uploads, process asynchronously and expose job history.
- FR10 Allow downloading the extracted markdown as `<name>.md`.
- FR11 Expose a health endpoint reporting model, max pages, concurrency.

## 5. API contract

### PUT /process  (compat with existing consumers)
- Request body: raw file bytes
- Header: `X-Filename` (original filename, used for job/DB naming)
- Response 200:
```json
{
  "page_content": "<markdown>",
  "metadata": {
    "source": "notes.pdf",
    "engine": "parse",
    "elapsed_seconds": 41.2,
    "pages_total": 12,
    "pages_parse": 10,
    "pages_pymupdf": 2,
    "all_pages_extracted": true,
    "page_results": [
      {"page": 1, "engine": "pymupdf", "chars": 1413, "error": "ReadTimeout"},
      {"page": 2, "engine": "parse",   "chars": 1301, "error": null}
    ]
  }
}
```
- Status codes: 200 ok, 400 empty body, 413 too large, 415 unsupported
  type, 500 extractor error.

### POST /parse  (multipart upload, async)
- Form field: `file`
- Response 202: `{"job_id": "<id>"}`

### Job endpoints
- `GET /api/jobs` — list, newest first
- `GET /api/jobs/{id}` — job status + metadata
- `GET /api/jobs/{id}/content` — `{"content": "<markdown>"}`
- `GET /api/jobs/{id}/download` — markdown file, `Content-Disposition:
  attachment; filename="<name>.md"`, `Content-Type: text/markdown; charset=utf-8`

### GET /health
`{"status":"ok","model":"parse-v5.1","max_pages":200,"concurrency":20}`

### Metadata rules
- For non-paginated types (DOCX/PPTX/HTML/TXT), set `pages_total: 1` and a
  single `page_results` entry whose `engine` names the extractor
  (e.g. `trafilatura`, `python-docx`, `python-pptx`).
- `all_pages_extracted` must be accurate — this is what lets agents stop
  retrying.

## 6. Output rules

- Output is GitHub-flavoured markdown.
- No raw HTML tables — convert to GFM pipe tables.
- No inline status markers in `page_content` (no `[fallback]`, `[FAILED]`,
  etc.). Status belongs only in metadata.
- Do not fabricate confidence scores — Cohere Parse does not return them.
- Preserve LaTeX math that Parse emits (`$...$` / `$$...$$`).
- Page separators (`<!-- page N -->`) are allowed for PDFs but must be a
  configurable toggle (default on) and must never render as visible text.
  When disabled, emit a horizontal rule or nothing per page.

## 7. Non-functional requirements

- Concurrency: global semaphore capping concurrent Cohere calls (default 20).
- Rate limit: stay under Cohere's 500 requests/minute.
- Memory: lightweight container; no local ML models or big binaries.
- Per-page timeout: 120s for Cohere calls (variable latency on complex pages).
- Performance target: ~12-page text PDF < 60s typical.
- Durability: jobs persisted to a mounted volume; survive restarts.
- Robustness: transient network failures must self-heal, not fail the doc.

## 8. Security

- `CO_API_KEY` supplied via environment; never committed, never baked into the image.
- Never log secret values.
- Sanitise filenames used in `Content-Disposition`.
- Run the container as non-root where feasible.

## 9. Configuration (environment variables)

| Var | Default | Meaning |
|---|---|---|
| CO_API_KEY | (required) | Cohere API key |
| PARSE_MODEL | parse-v5.1 | Cohere Parse model |
| TRANSCRIBE_MODEL | cohere-transcribe-2.0 | Cohere Transcribe model |
| TRANSCRIBE_LANGUAGE | auto | Language hint for transcription; `auto` detects |
| TRANSCRIBE_CONCURRENCY | 4 | Concurrent transcription calls |
| AUDIO_MAX_BYTES | 26214400 | Cohere request limit; larger audio is re-encoded down |
| MAX_PAGES | 200 | PDF page cap |
| PARSE_CONCURRENCY | 20 | Global concurrent Cohere calls |
| PER_DOC_PARALLELISM | 8 | Concurrent pages within one doc |
| PARSE_RETRIES | 3 | Retry attempts |
| RETRY_BACKOFF | 1.5 | Backoff multiplier (seconds) |
| DATA_DIR | /data | Job storage root |
| PORT | 8000 | Listen port |

## 10. Homelab wiring (done by the homelab agent once the repo is handed over)

Not part of standalone development, but design for it:
- Containerised; image built from the repo.
- NixOS systemd unit under `modules/server/`, `Type=oneshot` +
  `RemainAfterExit`, `docker run -d`, host port 8003 → container 8000.
- Volume: `/var/lib/<name>` → `/data`.
- Caddy: `parse.home.lab` → `127.0.0.1:8003`; `pdf.home.lab` →
  301 permanent redirect to `parse.home.lab{uri}`.
- Glance dashboard tile pointing at `parse.home.lab`.
- DNS: existing `*.home.lab` wildcard already resolves `parse.home.lab`.
- Existing consumers keep using the Docker hostname `<container>:8000`.

## 11. Tech stack

- Python 3.12, FastAPI + uvicorn.
- Libraries: httpx, PyMuPDF (`fitz`), trafilatura, python-docx (or mammoth),
  python-pptx.
- Cohere Parse is called directly at `https://api.cohere.com/v2/parse`
  (it is NOT OpenAI-compatible, so it cannot go through a chat gateway).
- No LibreOffice, no PaddleOCR, no local VLM.

## 12. Acceptance criteria / tests

1. Upload one sample of each supported type; assert non-empty markdown and
   correct `engine` in metadata.
2. PDF: multi-page; verify `page_results`, `all_pages_extracted`, and that a
   simulated Parse failure falls back to PyMuPDF rather than failing the page.
3. HTML: nav/boilerplate stripped; main content retained; table (if any)
   becomes a pipe table.
4. DOCX containing a table: renders as a markdown table.
5. Unsupported type → 415. Over 200 pages → 413. Empty body → 400.
6. Download returns `.md`, correct filename and content-type, content equals
   the extracted markdown.
7. Transient failure (kill DNS mid-run) does not fail the document.
8. No raw `<table>` remains in any output.

## 13. Known limitations

- Cohere Parse returns no confidence/quality scores.
- Cohere Parse emits tables as HTML (we convert to GFM; colspan/rowspan are
  flattened).
- trafilatura parses static HTML only; a JS-rendered HTML file will miss
  dynamically loaded content.
- GFM tables cannot represent merged cells faithfully.

## 14. Open questions

- Default for page markers in output (keep or drop by default)?
- Repo/container name (`docparse`? something else)?
- Should DOCX use python-docx (simple) or mammoth (better markdown styling)?
