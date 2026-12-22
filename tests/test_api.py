import asyncio
import contextlib

import fitz
import httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from app.config import Settings
from app.extract.base import ExtractedDoc, PageResult
from app.jobs import JobStore
from app.main import create_app


class FakeParse:
    def __init__(self, reply: str = "page text") -> None:
        self.reply = reply

    async def parse_image(self, image: bytes, mime: str = "image/jpeg") -> str:
        return self.reply

    async def aclose(self) -> None:
        return None


class FakeTranscribe:
    def __init__(self) -> None:
        self.calls = []

    async def transcribe(self, audio, filename, transcript_mode="verbatim"):
        self.calls.append((audio, filename, transcript_mode))
        return {
            "text": "hello there",
            "duration": 1.0,
            "language": "en",
            "words": [
                {"word": "hello", "start": 0.0, "end": 0.4},
                {"word": "there", "start": 0.5, "end": 0.9},
            ],
        }

    async def aclose(self) -> None:
        return None


def make_wav() -> bytes:
    return b"RIFF" + (40).to_bytes(4, "little") + b"WAVE" + b"fmt " + b"\x00" * 24


def make_pdf(pages: int = 2) -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), "page text")
    data = doc.tobytes()
    doc.close()
    return data


def make_settings(tmp_path, **over) -> Settings:
    values = {"co_api_key": SecretStr("secret-value"), "data_dir": tmp_path, "per_doc_parallelism": 1}
    values.update(over)
    return Settings(**values)


@contextlib.asynccontextmanager
async def running(settings: Settings):
    app = create_app(settings)
    async with LifespanManager(app):
        app.state.parse_client = FakeParse()
        app.state.transcribe_client = FakeTranscribe()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.fixture
async def client(tmp_path):
    async with running(make_settings(tmp_path)) as test_client:
        yield test_client


async def wait_for(client, job_id: str, timeout: float = 5.0) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        job = (await client.get(f"/api/jobs/{job_id}")).json()
        if job["status"] != "processing":
            return job
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"job {job_id} stayed processing")
        await asyncio.sleep(0.02)


async def completed_job(client, filename: str = "notes.pdf", pages: int = 2) -> str:
    response = await client.post(
        "/parse", files={"file": (filename, make_pdf(pages), "application/pdf")}
    )
    job_id = response.json()["job_id"]
    assert (await wait_for(client, job_id))["status"] == "done"
    return job_id


async def test_put_process_returns_the_spec_shape(client):
    response = await client.put(
        "/process", content=make_pdf(2), headers={"X-Filename": "notes.pdf"}
    )
    body = response.json()
    assert response.status_code == 200
    assert set(body) == {"page_content", "metadata"}
    metadata = body["metadata"]
    assert metadata["source"] == "notes.pdf"
    assert metadata["engine"] == "parse"
    assert metadata["pages_total"] == 2
    assert metadata["pages_parse"] == 2
    assert metadata["pages_pymupdf"] == 0
    assert metadata["all_pages_extracted"] is True
    assert [page["page"] for page in metadata["page_results"]] == [1, 2]
    assert body["page_content"].startswith("<!-- page 1 -->")
    assert "<!-- page 2 -->" in body["page_content"]


async def test_put_process_records_a_job(client):
    await client.put("/process", content=make_pdf(1), headers={"X-Filename": "kept.pdf"})
    jobs = (await client.get("/api/jobs")).json()
    assert [job["filename"] for job in jobs] == ["kept.pdf"]
    assert jobs[0]["status"] == "done"


async def test_empty_body_is_400(client):
    assert (await client.put("/process", content=b"")).status_code == 400


async def test_png_is_accepted_and_read_by_parse(client):
    from PIL import Image
    import io as _io

    buffer = _io.BytesIO()
    Image.new("RGB", (30, 12), "white").save(buffer, format="PNG")
    response = await client.put(
        "/process", content=buffer.getvalue(), headers={"X-Filename": "a.png"}
    )
    assert response.status_code == 200
    assert response.json()["metadata"]["engine"] == "parse"


async def test_unsupported_binary_is_415(client):
    response = await client.put(
        "/process", content=b"\x00\x01\x02\x03" + b"\xff" * 32, headers={"X-Filename": "blob.bin"}
    )
    assert response.status_code == 415


async def test_legacy_office_is_415_with_guidance(client):
    body = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
    response = await client.put("/process", content=body, headers={"X-Filename": "deck.ppt"})
    assert response.status_code == 415
    assert "pptx" in response.json()["detail"]


async def test_over_page_cap_is_413(tmp_path):
    async with running(make_settings(tmp_path, max_pages=2)) as client:
        response = await client.put("/process", content=make_pdf(3), headers={"X-Filename": "big.pdf"})
        assert response.status_code == 413


async def test_extractor_crash_is_500(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr("app.api.process.extract", boom)
    response = await client.put("/process", content=make_pdf(1), headers={"X-Filename": "x.pdf"})
    assert response.status_code == 500
    assert "kaboom" not in response.text


async def test_corrupt_pdf_is_500(client):
    response = await client.put(
        "/process", content=b"%PDF-1.7 broken", headers={"X-Filename": "x.pdf"}
    )
    assert response.status_code == 500


async def test_text_file_goes_through_process(client):
    response = await client.put(
        "/process", content=b"hello\r\nworld\r\n", headers={"X-Filename": "note.txt"}
    )
    body = response.json()
    assert response.status_code == 200
    assert body["page_content"] == "hello\nworld\n"
    assert body["metadata"]["engine"] == "text"
    assert body["metadata"]["pages_total"] == 1


async def test_post_parse_returns_202_and_completes(client):
    response = await client.post(
        "/parse", files={"file": ("notes.pdf", make_pdf(2), "application/pdf")}
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    job = await wait_for(client, job_id)
    assert job["status"] == "done"
    assert job["engine"] == "parse"
    assert job["pages_total"] == 2
    assert job["chars"] > 0


async def test_post_parse_rejects_an_empty_file(client):
    response = await client.post("/parse", files={"file": ("notes.pdf", b"", "application/pdf")})
    assert response.status_code == 400


async def test_jobs_list_is_newest_first(client):
    first = await completed_job(client, "a.pdf", 1)
    second = await completed_job(client, "b.pdf", 1)
    jobs = (await client.get("/api/jobs")).json()
    assert [job["id"] for job in jobs] == [second, first]


async def test_job_content_and_missing_jobs(client):
    job_id = await completed_job(client)
    content = (await client.get(f"/api/jobs/{job_id}/content")).json()["content"]
    assert content.startswith("<!-- page 1 -->")
    assert (await client.get("/api/jobs/doesnotexist")).status_code == 404
    assert (await client.get("/api/jobs/doesnotexist/content")).status_code == 404
    assert (await client.get("/api/jobs/doesnotexist/download")).status_code == 404


async def test_content_is_404_until_the_job_has_output(client, tmp_path):
    job = JobStore(tmp_path / "jobs").create("pending.pdf", 10)
    assert (await client.get(f"/api/jobs/{job.id}/content")).status_code == 404
    assert (await client.get(f"/api/jobs/{job.id}/download")).status_code == 404


async def test_download_headers_and_body_match_content(client):
    job_id = await completed_job(client)
    response = await client.get(f"/api/jobs/{job_id}/download")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert response.headers["content-disposition"] == 'attachment; filename="notes.md"'
    content = (await client.get(f"/api/jobs/{job_id}/content")).json()["content"]
    assert response.text == content


async def test_download_filename_cannot_break_the_header(client):
    job_id = await completed_job(client, 'résumé "final".pdf', 1)
    header = (await client.get(f"/api/jobs/{job_id}/download")).headers["content-disposition"]
    assert "\n" not in header
    ascii_part = header.split("filename=")[1].split(";")[0].strip().strip('"')
    assert '"' not in ascii_part and ascii_part.endswith(".md")
    assert "filename*=UTF-8''" in header


async def test_delete_removes_the_job_and_its_result(client):
    job_id = await completed_job(client)
    assert (await client.get(f"/api/jobs/{job_id}/content")).status_code == 200

    response = await client.delete(f"/api/jobs/{job_id}")

    assert response.status_code == 204
    assert response.content == b""
    assert (await client.get(f"/api/jobs/{job_id}")).status_code == 404
    assert (await client.get(f"/api/jobs/{job_id}/content")).status_code == 404
    assert job_id not in [job["id"] for job in (await client.get("/api/jobs")).json()]


async def test_delete_of_an_unknown_or_malformed_job_is_404(client):
    assert (await client.delete("/api/jobs/0123456789ab")).status_code == 404
    assert (await client.delete("/api/jobs/../../../etc")).status_code == 404


async def test_delete_cancels_a_job_that_is_still_running(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings)

    class SlowParse:
        async def parse_image(self, image: bytes, mime: str = "image/jpeg") -> str:
            await asyncio.sleep(30)
            return "never"

        async def aclose(self) -> None:
            return None

    async with LifespanManager(app):
        app.state.parse_client = SlowParse()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/parse", files={"file": ("slow.pdf", make_pdf(1), "application/pdf")}
            )
            job_id = response.json()["job_id"]
            await asyncio.sleep(0.15)
            assert (await client.get(f"/api/jobs/{job_id}")).json()["status"] == "processing"

            assert (await client.delete(f"/api/jobs/{job_id}")).status_code == 204

            assert (await client.get(f"/api/jobs/{job_id}")).status_code == 404
            assert not (app.state.store.root / job_id).exists()


async def test_health_reports_configuration(client):
    assert (await client.get("/health")).json() == {
        "status": "ok",
        "model": "parse-v5.1",
        "max_pages": 200,
        "concurrency": 20,
    }


async def test_health_does_not_leak_the_api_key(client):
    assert "secret-value" not in (await client.get("/health")).text


async def test_startup_marks_interrupted_jobs_failed(tmp_path):
    store = JobStore(tmp_path / "jobs")
    stale = store.create("half-done.pdf", 10)
    async with running(make_settings(tmp_path)) as client:
        job = (await client.get(f"/api/jobs/{stale.id}")).json()
        assert job["status"] == "failed"
        assert "interrupted" in job["error"]


async def test_async_upload_of_unsupported_type_fails_the_job(client):
    response = await client.post(
        "/parse", files={"file": ("deck.ppt", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, "application/vnd.ms-powerpoint")}
    )
    job = await wait_for(client, response.json()["job_id"])
    assert job["status"] == "failed"
    assert "pptx" in job["error"]


async def test_docs_and_markdown_are_extracted_end_to_end(client):
    response = await client.put(
        "/process",
        content=b"# Title\n\n| a | b |\n|---|---|\n| 1 | 2 |\n",
        headers={"X-Filename": "notes.md"},
    )
    assert response.status_code == 200
    assert response.json()["page_content"].startswith("# Title")


async def test_pasted_html_fragment_is_extracted(client):
    fragment = (
        "<div><p>Pasted paragraph about the study methods.</p>"
        "<p>Pasted paragraph about the measured outcomes.</p>"
        "<p>Pasted paragraph about next year's measurements.</p></div>"
    )
    response = await client.post(
        "/parse", files={"file": ("pasted-1.html", fragment.encode(), "text/html")}
    )
    job_id = response.json()["job_id"]
    job = await wait_for(client, job_id)
    assert job["status"] == "done"
    assert job["engine"] in {"trafilatura", "html-fallback"}
    content = (await client.get(f"/api/jobs/{job_id}/content")).json()["content"]
    assert "Pasted paragraph about the study methods." in content


async def test_pasted_tab_separated_rows_arrive_as_a_table(client):
    response = await client.post(
        "/parse", files={"file": ("pasted-1.csv", b"name,qty\nbolt,4\nnut,8\n", "text/csv")}
    )
    job_id = response.json()["job_id"]
    assert (await wait_for(client, job_id))["status"] == "done"
    content = (await client.get(f"/api/jobs/{job_id}/content")).json()["content"]
    assert content == "| name | qty |\n| --- | --- |\n| bolt | 4 |\n| nut | 8 |"


def test_app_state_is_built_from_settings(tmp_path):
    app = create_app(make_settings(tmp_path))
    assert app.state.settings.data_dir == tmp_path
    assert app.state.store.root == tmp_path / "jobs"
    assert ExtractedDoc("x", "text", [PageResult(1, "text", 1)])


async def test_audio_upload_transcribes_in_the_chosen_format(client):
    response = await client.post(
        "/parse",
        files={"file": ("clip.wav", make_wav(), "audio/wav")},
        data={"format": "srt", "transcript_mode": "clean"},
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    job = await wait_for(client, job_id)
    assert job["status"] == "done"
    assert job["engine"] == "cohere-transcribe"
    content = (await client.get(f"/api/jobs/{job_id}/content")).json()["content"]
    assert content == "1\n00:00:00,000 --> 00:00:00,900\nhello there\n"


async def test_audio_upload_defaults_to_plain_text(client):
    response = await client.post(
        "/parse", files={"file": ("clip.wav", make_wav(), "audio/wav")}
    )
    job_id = response.json()["job_id"]
    assert (await wait_for(client, job_id))["status"] == "done"
    content = (await client.get(f"/api/jobs/{job_id}/content")).json()["content"]
    assert content == "hello there"


async def test_audio_upload_rejects_an_unknown_format(client):
    response = await client.post(
        "/parse", files={"file": ("clip.wav", make_wav(), "audio/wav")}, data={"format": "pdf"}
    )
    assert response.status_code == 400
    assert "format" in response.json()["detail"]


async def test_audio_upload_rejects_an_unknown_transcript_mode(client):
    response = await client.post(
        "/parse",
        files={"file": ("clip.wav", make_wav(), "audio/wav")},
        data={"transcript_mode": "loud"},
    )
    assert response.status_code == 400


async def test_put_process_transcribes_audio_as_plain_text(client):
    response = await client.put(
        "/process", content=make_wav(), headers={"X-Filename": "clip.wav"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["page_content"] == "hello there"
    assert body["metadata"]["engine"] == "cohere-transcribe"
