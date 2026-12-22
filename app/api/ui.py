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
<title>parsr</title>
<link rel="stylesheet" href="/static/fonts.css">
<link rel="stylesheet" href="/static/index.css">
</head>
<body>
<header class="masthead">
  <h1 class="wordmark">parsr</h1>
</header>
<nav id="rail" aria-label="Documents" tabindex="-1">
  <button type="button" id="drop" class="drop" title="Upload a file, drop one anywhere, or paste">
    <svg class="drop-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M12 16V5m0 0L7.5 9.5M12 5l4.5 4.5M5 15v3a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-3" />
    </svg>
    <span class="drop-lead">Upload file</span>
  </button>
  <input id="file" type="file" hidden
    accept=".pdf,.docx,.pptx,.html,.htm,.txt,.md,.csv,.jpg,.jpeg,.png,.webp,.gif,.tif,.tiff,.bmp,.mp3,.mpga,.mpeg,.mp2,.wav,.flac,.ogg,.oga,.opus,.m4a,.m4b,.aac,.wma,.aiff,.aif,.webm,.mkv,.mp4,.m4v,.mov">
  <ol id="jobs" class="jobs"></ol>
  <p id="rail-empty" class="rail-empty">Nothing parsed yet.</p>
</nav>
<main id="sheet" data-initial-job="{job}" tabindex="-1">
  <div class="sheet-inner">
    <header id="doc-head" class="doc-head" hidden>
      <button type="button" id="back" class="text-button back">Back to documents</button>
      <h2 id="doc-name" class="doc-name"></h2>
      <p id="doc-meta" class="doc-meta"></p>
      <div class="doc-actions">
        <button type="button" id="copy" class="text-button">Copy markdown</button>
        <a id="download" class="solid-button" href="#" download>Download .md</a>
        <button type="button" id="delete" class="text-button danger">Delete</button>
      </div>
    </header>
    <article id="doc" class="doc" aria-live="polite"></article>
  </div>
</main>
<div id="audio-panel" class="audio-panel" hidden>
  <div class="audio-card" role="dialog" aria-modal="true" aria-label="Transcription options" tabindex="-1">
    <h3 class="audio-title">Transcribe <span id="audio-name"></span></h3>
    <fieldset class="audio-group">
      <legend>Output format</legend>
      <label><input type="radio" name="audio-format" value="text" checked> Plain text</label>
      <label><input type="radio" name="audio-format" value="md"> Timestamped markdown</label>
      <label><input type="radio" name="audio-format" value="srt"> SRT subtitles</label>
      <label><input type="radio" name="audio-format" value="vtt"> VTT subtitles</label>
    </fieldset>
    <fieldset class="audio-group">
      <legend>Transcript</legend>
      <label><input type="radio" name="audio-mode" value="verbatim" checked> Verbatim, as spoken</label>
      <label><input type="radio" name="audio-mode" value="clean"> Clean, filler words removed</label>
    </fieldset>
    <div class="audio-actions">
      <button type="button" id="audio-cancel" class="text-button">Cancel</button>
      <button type="button" id="audio-go" class="solid-button">Transcribe</button>
    </div>
  </div>
</div>
<div id="keys" class="keys" hidden>
  <div class="keys-card" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" tabindex="-1">
    <h3 class="keys-title">Keyboard</h3>
    <dl class="keys-list">
      <dt><kbd>j</kbd> <kbd>k</kbd></dt><dd>Next or previous document in the list, or scroll the page</dd>
      <dt><kbd>h</kbd> <kbd>l</kbd></dt><dd>Move to the document list, or back to the page</dd>
      <dt><kbd>u</kbd></dt><dd>Choose a file to parse</dd>
      <dt><kbd>c</kbd></dt><dd>Copy the markdown</dd>
      <dt><kbd>d</kbd></dt><dd>Download the markdown</dd>
      <dt><kbd>x</kbd></dt><dd>Delete the focused document and its result</dd>
      <dt><kbd>g</kbd> <kbd>G</kbd></dt><dd>Top or bottom of the page</dd>
      <dt><kbd>r</kbd></dt><dd>Refresh the list</dd>
      <dt><kbd>q</kbd></dt><dd>Close the document</dd>
      <dt><kbd>?</kbd></dt><dd>Show this list</dd>
    </dl>
    <p class="keys-hint">Escape closes this.</p>
  </div>
</div>
<script src="/static/vendor/marked.min.js"></script>
<script src="/static/ui.js"></script>
</body>
</html>
"""


def shell_html(settings: Settings, job_id: str = "") -> str:
    return SHELL.replace("{job}", html.escape(job_id))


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
