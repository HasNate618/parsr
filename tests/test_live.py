"""Live checks against the real Cohere API. Skipped when CO_API_KEY is unset."""

import os

import fitz
import httpx
import pytest
from asgi_lifespan import LifespanManager

from app.config import Settings
from app.main import create_app

pytestmark = pytest.mark.live

needs_key = pytest.mark.skipif(not os.environ.get("CO_API_KEY"), reason="needs a real CO_API_KEY")


def small_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 96), "Live smoke test", fontsize=18)
    page.insert_text((72, 130), "This sentence exists so the extractor has text to return.", fontsize=11)
    second = doc.new_page()
    second.insert_text((72, 96), "Second page", fontsize=18)
    second.insert_text((72, 130), "A second page proves the per-page path end to end.", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def jpeg() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 110), "Scanned page", fontsize=22)
    pixmap = page.get_pixmap(dpi=150)
    data = pixmap.tobytes("jpeg")
    doc.close()
    return data


async def call(client, path, content, filename, **kwargs):
    headers = {"X-Filename": filename}
    return await client.put(path, content=content, headers=headers, **kwargs)


@pytest.fixture
async def live_client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=300) as client:
            yield client


@needs_key
async def test_live_pdf_round_trip(live_client):
    response = await call(live_client, "/process", small_pdf(), "smoke.pdf")
    assert response.status_code == 200
    metadata = response.json()["metadata"]
    assert metadata["pages_total"] == 2
    assert metadata["pages_parse"] >= 1
    assert metadata["all_pages_extracted"] is True
    assert response.json()["page_content"].strip()
    assert all(page["chars"] > 0 for page in metadata["page_results"])


@needs_key
async def test_live_jpeg_round_trip(live_client):
    response = await call(live_client, "/process", jpeg(), "scan.jpg")
    assert response.status_code == 200
    body = response.json()
    assert body["metadata"]["pages_total"] == 1
    assert body["metadata"]["engine"] == "parse"
    assert body["page_content"].strip()


@needs_key
async def test_live_server_never_echoes_the_key(live_client):
    response = await call(live_client, "/process", small_pdf(), "smoke.pdf")
    key = os.environ["CO_API_KEY"]
    assert key not in response.text
    assert key not in (await live_client.get("/health")).text
