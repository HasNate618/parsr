import pytest

from app.config import Settings
from app.extract.base import PageResult
from app.extract.images import extract_image


class FakeParse:
    def __init__(self, reply="## scanned", error=None):
        self.reply = reply
        self.error = error or TimeoutError("t")

    async def parse_image(self, image, mime="image/jpeg"):
        if self.reply is None:
            raise self.error
        return self.reply


@pytest.fixture
def settings():
    return Settings(co_api_key="k")


async def test_jpeg_goes_through_parse_with_single_page_metadata(settings):
    doc = await extract_image(b"\xff\xd8\xff", settings, FakeParse(reply="## scanned"))
    assert doc.markdown == "## scanned"
    assert doc.engine == "parse"
    assert doc.page_results == [PageResult(1, "parse", len("## scanned"), None)]


async def test_image_parse_failure_is_a_failed_page(settings):
    doc = await extract_image(b"\xff\xd8\xff", settings, FakeParse(reply=None))
    assert doc.all_pages_extracted is False
    assert doc.page_results[0].engine == "failed"
    assert doc.page_results[0].error == "TimeoutError"


async def test_empty_image_response_is_failed(settings):
    doc = await extract_image(b"\xff\xd8\xff", settings, FakeParse(reply=""))
    assert doc.page_results[0].engine == "failed"
    assert doc.page_results[0].error == "empty response"


async def test_image_tables_are_converted(settings):
    reply = "<table><tr><th>a</th></tr><tr><td>1</td></tr></table>"
    doc = await extract_image(b"\xff\xd8\xff", settings, FakeParse(reply=reply))
    assert "| a |" in doc.markdown
    assert "<table" not in doc.markdown.lower()
