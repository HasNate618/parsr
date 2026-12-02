"""Server-rendered shell; the document view itself is client-side."""

from __future__ import annotations

import html
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from app.config import Settings

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

router = APIRouter()

SHELL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>parse</title>
<link rel="stylesheet" href="/static/fonts.css">
<link rel="stylesheet" href="/static/index.css">
</head>
<body>
<header class="masthead">
  <h1 class="wordmark">parse</h1>
  <p class="spec">{spec}</p>
</header>
<nav id="rail" aria-label="Documents">
  <div id="drop" class="drop">
    <p class="drop-lead">Add a document</p>
    <button type="button" id="browse" class="text-button">Browse files</button>
    <p class="drop-note">PDF, Word, slides, HTML, text, CSV or a JPEG. Drop a file anywhere on this page, or paste text or an image.</p>
    <input id="file" type="file" hidden
      accept=".pdf,.docx,.pptx,.html,.htm,.txt,.md,.csv,.jpg,.jpeg">
  </div>
  <ol id="jobs" class="jobs"></ol>
  <p id="rail-empty" class="rail-empty">Nothing parsed yet.</p>
</nav>
<main id="sheet" data-initial-job="{job}">
  <div class="sheet-inner">
    <header id="doc-head" class="doc-head" hidden>
      <h2 id="doc-name" class="doc-name"></h2>
      <p id="doc-meta" class="doc-meta"></p>
      <div class="doc-actions">
        <button type="button" id="copy" class="text-button">Copy markdown</button>
        <a id="download" class="solid-button" href="#" download>Download .md</a>
      </div>
    </header>
    <article id="doc" class="doc" aria-live="polite"></article>
  </div>
</main>
<script src="/static/vendor/marked.min.js"></script>
<script src="/static/ui.js"></script>
</body>
</html>
"""


def shell_html(settings: Settings, job_id: str = "") -> str:
    spec = f"{settings.parse_model}, up to {settings.max_pages} pages"
    return SHELL.replace("{spec}", html.escape(spec)).replace("{job}", html.escape(job_id))


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    return HTMLResponse(shell_html(request.app.state.settings))


@router.get("/job/{job_id}", response_class=HTMLResponse)
async def job_page(request: Request, job_id: str) -> HTMLResponse:
    if request.app.state.store.get(job_id) is None:
        raise HTTPException(404, detail="job not found")
    return HTMLResponse(shell_html(request.app.state.settings, job_id))


@router.get("/ui.js")
async def ui_script() -> FileResponse:
    """Old bookmarks pointed at /ui.js; keep serving it."""
    return FileResponse(STATIC_DIR / "ui.js", media_type="application/javascript")
