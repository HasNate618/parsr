import io

import pytest

from app.config import Settings
from app.extract.base import PageResult
from app.extract.images import extract_image


def jpeg_bytes() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buffer, format="JPEG")
    return buffer.getvalue()


def png_bytes() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class FakeParse:
    def __init__(self, reply="## scanned", error=None):
        self.reply = reply
        self.error = error or TimeoutError("t")
        self.received = None

    async def parse_image(self, image, mime="image/jpeg"):
        self.received = (image, mime)
        if self.reply is None:
            raise self.error
        return self.reply


@pytest.fixture
def settings():
    return Settings(co_api_key="k")


async def test_jpeg_goes_through_parse_with_single_page_metadata(settings):
    doc = await extract_image(jpeg_bytes(), settings, FakeParse(reply="## scanned"))
    assert doc.markdown == "## scanned"
    assert doc.engine == "parse"
    assert doc.page_results == [PageResult(1, "parse", len("## scanned"), None)]


async def test_image_parse_failure_is_a_failed_page(settings):
    doc = await extract_image(jpeg_bytes(), settings, FakeParse(reply=None))
    assert doc.all_pages_extracted is False
    assert doc.page_results[0].engine == "failed"
    assert doc.page_results[0].error == "TimeoutError"


async def test_empty_image_response_is_failed(settings):
    doc = await extract_image(jpeg_bytes(), settings, FakeParse(reply=""))
    assert doc.page_results[0].engine == "failed"
    assert doc.page_results[0].error == "empty response"


async def test_image_tables_are_converted(settings):
    reply = "<table><tr><th>a</th></tr><tr><td>1</td></tr></table>"
    doc = await extract_image(jpeg_bytes(), settings, FakeParse(reply=reply))
    assert "| a |" in doc.markdown
    assert "<table" not in doc.markdown.lower()


async def test_png_is_converted_to_jpeg_before_parse(settings):
    client = FakeParse(reply="## scanned png")
    doc = await extract_image(png_bytes(), settings, client)
    image, mime = client.received
    assert image.startswith(b"\xff\xd8\xff")  # JPEG magic
    assert mime == "image/jpeg"
    assert doc.markdown == "## scanned png"


async def test_undecodable_image_is_unsupported_not_a_crash(settings):
    from app.extract.base import UnsupportedType

    with pytest.raises(UnsupportedType):
        await extract_image(b"\x89PNG\r\n\x1a\n not really a png", settings, FakeParse())
