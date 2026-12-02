"""On-disk job store.

One directory per job holding `job.json` and, once extraction succeeds,
`output.md`. Writes replace atomically, so a crash mid-write leaves the previous
version intact and the dashboard's polling never reads a torn file.
"""

from __future__ import annotations

import json
import os
import shutil
import re
import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from app.extract.base import ExtractedDoc

_JOB_ID = re.compile(r"^[a-f0-9]{1,64}$")
_MAX_FILENAME = 255


@dataclass
class Job:
    id: str
    filename: str
    size_bytes: int
    status: str
    created_at: float
    finished_at: float | None = None
    elapsed_seconds: float | None = None
    engine: str | None = None
    chars: int | None = None
    pages_total: int | None = None
    pages_parse: int | None = None
    pages_pymupdf: int | None = None
    all_pages_extracted: bool | None = None
    page_results: list[dict] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Job":
        known = {f.name for f in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in known})


class JobStore:
    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def ensure(self) -> None:
        """Create the storage root. Called at startup so an unwritable
        DATA_DIR fails loudly then, not on the first upload."""
        self._root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def create(self, filename: str, size_bytes: int) -> Job:
        job = Job(
            id=uuid.uuid4().hex[:12],
            filename=(filename or "document")[:_MAX_FILENAME],
            size_bytes=size_bytes,
            status="processing",
            created_at=time.time(),
        )
        self._dir(job.id).mkdir(parents=True, exist_ok=True, mode=0o700)
        self.save(job)
        return job

    def save(self, job: Job) -> None:
        directory = self._dir(job.id)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = directory / f".job.json.{uuid.uuid4().hex}.tmp"
        temporary.write_text(json.dumps(job.to_dict()), encoding="utf-8")
        os.replace(temporary, directory / "job.json")

    def get(self, job_id: str) -> Job | None:
        try:
            raw = (self._dir(job_id) / "job.json").read_text(encoding="utf-8")
            return Job.from_dict(json.loads(raw))
        except (OSError, ValueError, TypeError):
            return None

    def list(self) -> list[Job]:
        jobs = []
        try:
            entries = list(self._root.iterdir())
        except OSError:
            return []
        for entry in entries:
            if not entry.is_dir():
                continue
            job = self.get(entry.name)
            if job is not None:
                jobs.append(job)
        return sorted(jobs, key=lambda job: job.created_at, reverse=True)

    def write_content(self, job_id: str, markdown: str) -> None:
        directory = self._dir(job_id)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = directory / f".output.md.{uuid.uuid4().hex}.tmp"
        temporary.write_text(markdown, encoding="utf-8")
        os.replace(temporary, directory / "output.md")

    def read_content(self, job_id: str) -> str | None:
        try:
            return (self._dir(job_id) / "output.md").read_text(encoding="utf-8")
        except (OSError, ValueError):
            return None

    def delete(self, job_id: str) -> bool:
        """Remove a job's directory and everything in it. False if it was absent."""
        try:
            directory = self._dir(job_id)
        except ValueError:
            return False
        if not directory.is_dir():
            return False
        shutil.rmtree(directory, ignore_errors=True)
        return not directory.exists()

    def complete(self, job: Job, doc: ExtractedDoc, elapsed_seconds: float) -> Job:
        self.write_content(job.id, doc.markdown)
        job.status = "done"
        job.error = None
        job.finished_at = time.time()
        job.elapsed_seconds = elapsed_seconds
        job.engine = doc.engine
        job.chars = len(doc.markdown)
        job.pages_total = doc.pages_total
        job.pages_parse = doc.pages_parse
        job.pages_pymupdf = doc.pages_pymupdf
        job.all_pages_extracted = doc.all_pages_extracted
        job.page_results = doc.metadata(job.filename, elapsed_seconds)["page_results"]
        self.save(job)
        return job

    def fail(self, job: Job, error: str) -> Job:
        job.status = "failed"
        job.error = error
        job.finished_at = time.time()
        self.save(job)
        return job

    def recover_interrupted(self) -> int:
        """Jobs left `processing` by a restart can never finish; mark them."""
        recovered = 0
        for job in self.list():
            if job.status == "processing":
                self.fail(job, "interrupted by restart")
                recovered += 1
        return recovered

    def _dir(self, job_id: str) -> Path:
        if not _JOB_ID.match(job_id or ""):
            raise ValueError(f"invalid job id: {job_id!r}")
        return self._root / job_id
