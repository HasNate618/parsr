"""HTTP surface: the compatible raw-bytes endpoint, async uploads, jobs, health."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from urllib.parse import quote

from fastapi import Response, APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.extract.audio import AUDIO_FORMATS, TRANSCRIPT_MODES
from app.extract.base import ExtractorError, TooManyPages, UnsupportedType
from app.extract.dispatch import extract
from app.jobs import Job

logger = logging.getLogger("parsr.api")

router = APIRouter()


@router.put("/process")
async def process(request: Request) -> JSONResponse:
    """Raw bytes in, markdown out. The contract Campus and Open WebUI already use."""
    settings = request.app.state.settings
    store = request.app.state.store
    filename = request.headers.get("x-filename") or "document"
    body = await request.body()
    if not body:
        raise HTTPException(400, detail="empty request body")

    job = store.create(filename, len(body))
    started = time.perf_counter()
    try:
        doc = await extract(
            body, filename, settings, request.app.state.parse_client,
            transcribe_client=request.app.state.transcribe_client,
        )
    except UnsupportedType as exc:
        store.fail(job, str(exc))
        raise HTTPException(415, detail=str(exc)) from exc
    except TooManyPages as exc:
        store.fail(job, str(exc))
        raise HTTPException(413, detail=str(exc)) from exc
    except ExtractorError as exc:
        store.fail(job, str(exc))
        raise HTTPException(500, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("extraction failed for %s", filename)
        store.fail(job, type(exc).__name__)
        raise HTTPException(500, detail="extraction failed") from exc

    elapsed = round(time.perf_counter() - started, 1)
    store.complete(job, doc, elapsed)
    return JSONResponse(
        {"page_content": doc.markdown, "metadata": doc.metadata(filename, elapsed)}
    )


@router.post("/parse", status_code=202)
async def parse(request: Request) -> JSONResponse:
    """Multipart upload; the work happens in the background. Audio uploads may
    carry `format` (text/md/srt/vtt) and `transcript_mode` (verbatim/clean)."""
    form = await request.form()
    file = form.get("file")
    if file is None or not hasattr(file, "read"):
        raise HTTPException(400, detail="missing file field")
    body = await file.read()
    if not body:
        raise HTTPException(400, detail="empty file")

    fmt = str(form.get("format") or "text").lower()
    if fmt not in AUDIO_FORMATS:
        raise HTTPException(400, detail=f"format must be one of: {', '.join(AUDIO_FORMATS)}")
    mode = str(form.get("transcript_mode") or "verbatim").lower()
    if mode not in TRANSCRIPT_MODES:
        raise HTTPException(400, detail=f"transcript_mode must be one of: {', '.join(TRANSCRIPT_MODES)}")
    options = {"format": fmt, "transcript_mode": mode}

    job = request.app.state.store.create(file.filename or "document", len(body))
    task = asyncio.create_task(_run_job(request.app, job, body, options))
    task.job_id = job.id
    tasks: set = request.app.state.tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return JSONResponse({"job_id": job.id}, status_code=202)


async def _run_job(app, job: Job, body: bytes, options: dict | None = None) -> None:
    started = time.perf_counter()
    try:
        doc = await extract(
            body, job.filename, app.state.settings, app.state.parse_client,
            options, transcribe_client=app.state.transcribe_client,
        )
    except (UnsupportedType, TooManyPages, ExtractorError) as exc:
        app.state.store.fail(job, str(exc))
    except asyncio.CancelledError:
        app.state.store.fail(job, "cancelled")
        raise
    except Exception as exc:
        logger.exception("job %s failed", job.id)
        app.state.store.fail(job, f"{type(exc).__name__}: {exc}")
    else:
        app.state.store.complete(job, doc, round(time.perf_counter() - started, 1))


@router.get("/api/jobs")
async def list_jobs(request: Request) -> JSONResponse:
    return JSONResponse([job.to_dict() for job in request.app.state.store.list()])


@router.get("/api/jobs/{job_id}")
async def get_job(request: Request, job_id: str) -> JSONResponse:
    job = request.app.state.store.get(job_id)
    if job is None:
        raise HTTPException(404, detail="job not found")
    return JSONResponse(job.to_dict())


@router.delete("/api/jobs/{job_id}", status_code=204)
async def delete_job(request: Request, job_id: str) -> Response:
    """Drop the job and its output. A running job is cancelled first, so it
    cannot write a fresh job file into the directory we are about to remove."""
    store = request.app.state.store
    if store.get(job_id) is None:
        raise HTTPException(404, detail="job not found")

    for task in list(request.app.state.tasks):
        if getattr(task, "job_id", None) == job_id:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    if not store.delete(job_id):
        raise HTTPException(404, detail="job not found")
    return Response(status_code=204)


@router.get("/api/jobs/{job_id}/content")
async def job_content(request: Request, job_id: str) -> JSONResponse:
    store = request.app.state.store
    if store.get(job_id) is None:
        raise HTTPException(404, detail="job not found")
    content = store.read_content(job_id)
    if content is None:
        raise HTTPException(404, detail="content not available")
    return JSONResponse({"content": content})


@router.get("/api/jobs/{job_id}/download")
async def job_download(request: Request, job_id: str) -> Response:
    store = request.app.state.store
    job = store.get(job_id)
    if job is None:
        raise HTTPException(404, detail="job not found")
    content = store.read_content(job_id)
    if content is None:
        raise HTTPException(404, detail="content not available")
    return Response(
        content=content.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": _content_disposition(job.filename)},
    )


@router.get("/health")
async def health(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    return JSONResponse(
        {
            "status": "ok",
            "model": settings.parse_model,
            "max_pages": settings.max_pages,
            "concurrency": settings.parse_concurrency,
        }
    )


def _content_disposition(filename: str) -> str:
    """A header that cannot be broken by quotes, newlines or non-ASCII names."""
    original = os.path.splitext(os.path.basename(filename or "document"))[0][:100] or "document"
    ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", original).strip("._") or "document"
    header = f'attachment; filename="{ascii_name}.md"'
    if ascii_name != original:
        header += f"; filename*=UTF-8''{quote(original + '.md', safe='')}"
    return header
