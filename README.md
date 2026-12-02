# parsr

One HTTP service that turns documents into clean, GitHub-flavoured markdown for
RAG ingestion and agent consumption, with extraction metadata that says exactly
what happened to every page.

Replaces `pdf-parse`. `PUT /process` keeps the contract Campus and Open WebUI
already call, so existing consumers need no change.

## Supported types

| Input | Extractor | Page metadata |
|---|---|---|
| PDF | Cohere Parse v5.0 per page, PyMuPDF per-page fallback | one entry per page, engine `parse` / `pymupdf` / `failed` |
| JPEG, PNG, WebP, GIF, TIFF, BMP | converted to JPEG, then Cohere Parse v5.0 | one page, engine `parse` |
| DOCX | python-docx (document order), mammoth fallback | one page, engine `python-docx` / `mammoth` |
| PPTX | python-pptx, one section per slide | one page, engine `python-pptx` |
| HTML | trafilatura main-content extraction | one page, engine `trafilatura` / `html-fallback` |
| TXT / MD / CSV | normalise; CSV becomes a GFM pipe table | one page, engine `text` / `csv` |
| legacy `.ppt`/`.doc`/`.xls` | **not supported** → `415` | — |

Legacy Office files are refused on purpose: Cohere Parse takes rendered page
images, rendering them would need LibreOffice, and the service stays
dependency-light. Save the file as `.pptx`/`.docx` and it works. Type detection
is by magic bytes, so a DOCX named `.pdf` still takes the DOCX path.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `PUT` | `/process` | raw bytes + `X-Filename` header → `{page_content, metadata}` (compatible with the old service) |
| `POST` | `/parse` | multipart field `file` → `202 {"job_id"}` |
| `GET` | `/api/jobs` | job list, newest first |
| `GET` | `/api/jobs/{id}` | one job's status and metadata |
| `GET` | `/api/jobs/{id}/content` | `{"content": "<markdown>"}` |
| `GET` | `/api/jobs/{id}/download` | `<name>.md` attachment |
| `DELETE` | `/api/jobs/{id}` | `204`; removes the job, its status and its markdown |
| `GET` | `/health` | `{"status","model","max_pages","concurrency"}` |
| `GET` | `/` | dashboard: upload, live job list, reading view, copy, download |

## Keyboard

| Key | Does |
|---|---|
| `j` / `k` | next or previous document in the list, or scroll the page |
| `h` / `l` | move to the document list, or back to the page |
| `u` | choose a file |
| `c` / `d` | copy or download the markdown |
| `x` | delete the focused document and its result |
| `g` / `G` | top or bottom of the page |
| `r` | refresh the list |
| `q` | close the document |
| `?` | the full list |

Deleting is immediate and there is no undo: the row's `×` and the document's
Delete button remove the job directory with the status and the markdown in it.
A job that is still running is cancelled first.

Paste text, a spreadsheet selection, a web page fragment or an image with
`Ctrl/Cmd+V` anywhere on the page; drop a file anywhere too. On a phone the list
and the document are separate screens, with *Back to documents* at the top of
the document.

Status codes: `200` ok, `202` accepted, `400` empty body, `413` over the page
cap, `415` unsupported type, `500` extractor failure.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `CO_API_KEY` | (required for PDF/images) | Cohere API key |
| `PARSE_MODEL` | `parse-v5.0` | Cohere Parse model |
| `MAX_PAGES` | `200` | PDF page cap |
| `PARSE_CONCURRENCY` | `20` | concurrent Cohere calls, process-wide |
| `PER_DOC_PARALLELISM` | `8` | concurrent pages within one document |
| `PARSE_RETRIES` | `3` | retries on transient failures |
| `RETRY_BACKOFF` | `1.5` | backoff multiplier, in seconds |
| `PARSE_RPM` | `500` | request budget per rolling minute |
| `PARSE_PAGE_TIMEOUT` | `120` | per-page Cohere timeout, in seconds |
| `PAGE_MARKERS` | `1` | `<!-- page N -->` markers; `0` emits `---` rules |
| `DATA_DIR` | `/data` | job storage root |
| `PORT` | `8000` | listen port |

Transient failures (DNS, timeouts, 408/429/5xx) are retried with backoff and
`Retry-After` respected; permanent 4xx are not. A page Parse cannot read is read
again by PyMuPDF, and only then marked `failed` — the document still returns,
with `all_pages_extracted: false` so a caller knows.

## Run it

```bash
uv sync
export CO_API_KEY=...           # optional; without it PDFs use the PyMuPDF path
uv run uvicorn app.main:app --port 8000
```

```bash
docker compose up --build       # container name pdf-parse, host port 8003
```

The image runs as uid 1000, reads the key from the environment only, and makes
no network calls except to `api.cohere.com` — fonts and the markdown renderer
are vendored, and the page loads nothing from a CDN.

## Test

```bash
uv run pytest -q            # 128 unit tests, no network, no key
CO_API_KEY=... uv run pytest -m live -v    # real Cohere calls
uv run python scripts/smoke.py path/to.pdf --url http://127.0.0.1:8000
```

`scripts/fetch_fonts.sh` re-downloads the two typefaces and `marked` if you want
to refresh them; the results are committed, so a build needs no network.

## Layout

```
app/config.py       settings (§9 env vars)
app/detect.py       magic-byte type detection
app/cohere.py       Parse client: retry, rpm window, concurrency cap
app/extract/        one extractor per family + dispatch
app/markdown/       HTML→GFM tables, page markers
app/jobs.py         atomic on-disk job store, restart recovery
app/api/            HTTP surface and the dashboard shell
app/static/         stylesheet, client script, fonts, vendored marked
```

Design decisions and the reasoning behind them: `DESIGN.md`. Original brief:
`REQUIREMENTS.md`. Implementation plan:
`docs/superpowers/plans/2026-12-01-docparse.md` (historical).

## Homelab handover

Left to the homelab agent (REQUIREMENTS.md §10): the systemd unit under
`modules/server/` (`Type=oneshot` + `RemainAfterExit`, `docker run -d`, host
port 8003 → container 8000), the `/var/lib/<name>` volume, Caddy hostnames
`parse.home.lab` and the `pdf.home.lab` redirect, and the Glance tile. The
container name stays `pdf-parse` so Docker-network consumers keep resolving.
