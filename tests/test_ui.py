import contextlib

import fitz
import httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from app.config import Settings
from app.main import create_app
from app.api.ui import STATIC_DIR


class FakeParse:
    async def parse_image(self, image: bytes, mime: str = "image/jpeg") -> str:
        return "page text"

    async def aclose(self) -> None:
        return None


def make_pdf(pages: int = 1) -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), "page text")
    data = doc.tobytes()
    doc.close()
    return data


@contextlib.asynccontextmanager
async def running(tmp_path):
    app = create_app(Settings(co_api_key=SecretStr("secret-value"), data_dir=tmp_path))
    async with LifespanManager(app):
        app.state.parse_client = FakeParse()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.fixture
async def client(tmp_path):
    async with running(tmp_path) as test_client:
        yield test_client


async def completed_job(client) -> str:
    response = await client.post("/parse", files={"file": ("notes.pdf", make_pdf(1), "application/pdf")})
    job_id = response.json()["job_id"]
    for _ in range(200):
        job = (await client.get(f"/api/jobs/{job_id}")).json()
        if job["status"] != "processing":
            return job_id
        await __import__("asyncio").sleep(0.02)
    raise AssertionError("job never finished")


async def test_root_renders_the_shell(client):
    response = await client.get("/")
    html = response.text
    assert response.status_code == 200
    for element_id in ('id="rail"', 'id="sheet"', 'id="drop"', 'id="jobs"', 'id="file"', 'id="copy"', 'id="download"'):
        assert element_id in html
    assert 'data-initial-job=""' in html


async def test_wordmark_is_parsr(client):
    html = (await client.get("/")).text
    assert '<h1 class="wordmark">parsr</h1>' in html
    assert "<title>parsr</title>" in html


async def test_header_no_longer_shows_the_model_or_page_limit(client):
    html = (await client.get("/")).text
    assert "parse-v5.0, up to 200 pages" not in html
    assert 'class="spec"' not in html


async def test_upload_control_is_one_button_with_an_icon_and_short_label(client):
    html = (await client.get("/")).text
    assert 'id="drop"' in html and 'class="drop"' in html
    assert 'class="drop-icon"' in html
    assert "Upload file" in html
    assert "Drop a file, paste from the clipboard" not in html
    assert "Add a document" not in html


async def test_narrow_layout_shows_the_list_or_the_document(client):
    css = (await client.get("/static/index.css")).text
    script = (await client.get("/static/ui.js")).text
    assert 'body[data-view="list"] #sheet' in css
    assert 'body[data-view="doc"] #rail' in css
    assert "function setView(" in script
    assert "setView(\"doc\")" in script and "setView(\"list\")" in script


async def test_document_has_a_way_back_to_the_list(client):
    html = (await client.get("/")).text
    assert 'id="back"' in html and "Back to documents" in html
    assert 'backButton.addEventListener("click", closeDocument)' in (await client.get("/static/ui.js")).text


async def test_keyboard_help_lists_the_shortcuts(client):
    html = (await client.get("/")).text
    assert 'id="keys"' in html
    for key in ("<kbd>j</kbd>", "<kbd>k</kbd>", "<kbd>h</kbd>", "<kbd>l</kbd>", "<kbd>u</kbd>", "<kbd>c</kbd>", "<kbd>d</kbd>", "<kbd>q</kbd>", "<kbd>?</kbd>"):
        assert key in html


async def test_job_page_embeds_the_job_id(client):
    job_id = await completed_job(client)
    html = (await client.get(f"/job/{job_id}")).text
    assert f'data-initial-job="{job_id}"' in html


async def test_unknown_job_page_is_404(client):
    assert (await client.get("/job/doesnotexist")).status_code == 404


async def test_static_assets_are_served(client):
    css = await client.get("/static/index.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    script = await client.get("/static/ui.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]


async def test_markdown_renderer_is_vendored(client):
    response = await client.get("/static/vendor/marked.min.js")
    assert response.status_code == 200
    assert len(response.text) > 10_000


async def test_fonts_are_self_hosted_and_no_cdn_is_referenced(client):
    fonts_css = await client.get("/static/fonts.css")
    assert fonts_css.status_code == 200
    assert "@font-face" in fonts_css.text
    assert "fonts.gstatic.com" not in fonts_css.text
    shell = (await client.get("/")).text
    assert "fonts.googleapis" not in shell and "cdn.jsdelivr" not in shell
    assert any(STATIC_DIR.joinpath("fonts").glob("*.woff2"))


async def test_stylesheet_uses_the_design_tokens(client):
    css = (await client.get("/static/index.css")).text
    for token in ("--desk: #0f1113", "--sheet: #16191d", "--accent: #37b0c4", "--font-doc: \"Newsreader\""):
        assert token in css.lower() or token in css


async def test_ui_js_drops_raw_html_from_parse_output(client):
    script = (await client.get("/static/ui.js")).text
    assert "renderer.html" in script
    assert "innerHTML" in script


async def test_ui_js_turns_image_references_into_captions(client):
    script = (await client.get("/static/ui.js")).text
    assert "renderer.image" in script
    assert 'class="figure"' in script


async def test_ui_js_wires_vim_keys(client):
    script = (await client.get("/static/ui.js")).text
    assert 'addEventListener("keydown"' in script
    for key in ('case "j"', 'case "k"', 'case "h"', 'case "l"', 'case "u"', 'case "c"', 'case "d"', 'case "g"', 'case "G"', 'case "r"', 'case "q"', 'case "?"'):
        assert key in script
    assert "event.metaKey || event.ctrlKey || event.altKey" in script  # never steal browser shortcuts


async def test_rail_keeps_keyboard_focus_across_rerenders(client):
    script = (await client.get("/static/ui.js")).text
    assert "focusedId" in script
    assert "dataset.id" in script


async def test_rail_rows_show_a_date(client):
    script = (await client.get("/static/ui.js")).text
    assert "job-date" in script
    assert "toLocaleDateString" in script


async def test_running_job_has_an_animation(client):
    script = (await client.get("/static/ui.js")).text
    css = (await client.get("/static/index.css")).text
    assert 'button.className = `job-link ${job.status}`' in script
    assert "@keyframes sweep" in css
    assert ".job-link.processing::after" in css
    assert "prefers-reduced-motion" in css


async def test_panes_do_not_draw_a_full_height_focus_ring(client):
    css = (await client.get("/static/index.css")).text
    assert "#rail:focus-visible" in css and "#sheet:focus-visible" in css
    script = (await client.get("/static/ui.js")).text
    # l focuses the pane itself, and the pane draws no ring, so nothing lights up
    assert 'sheet.focus({ preventScroll: true })' in script
    assert "copyButton.focus" not in script


async def test_j_and_k_scroll_by_a_screen_share_not_a_fixed_nudge(client):
    script = (await client.get("/static/ui.js")).text
    assert "function scrollStep()" in script
    assert "sheet.clientHeight * 0.15" in script
    assert "sheet.scrollBy({ top: scrollStep()" in script
    assert "sheet.scrollBy({ top: -scrollStep()" in script


async def test_panes_reserve_a_scrollbar_gutter_and_a_wider_measure(client):
    css = (await client.get("/static/index.css")).text
    assert "scrollbar-gutter: stable" in css
    assert "--measure: 78ch" in css
    assert "calc(var(--measure)" in css


async def test_a_new_upload_takes_keyboard_focus(client):
    script = (await client.get("/static/ui.js")).text
    assert "function focusJob(" in script
    assert "focusJob(job_id)" in script


async def test_reading_state_is_centred_and_animated(client):
    css = (await client.get("/static/index.css")).text
    script = (await client.get("/static/ui.js")).text
    assert "place-items: center" in css
    assert "@keyframes pulse" in css
    assert ".dots span" in css
    assert 'inner.append(dots())' not in script  # built through the helper
    assert "heading.append(dots())" in script
    assert 'sweep.className = "sweep"' in script


async def test_each_row_and_the_open_document_can_be_deleted(client):
    shell = (await client.get("/")).text
    script = (await client.get("/static/ui.js")).text
    css = (await client.get("/static/index.css")).text
    assert 'id="delete"' in shell
    assert 'job-delete' in script
    assert 'method: "DELETE"' in script
    assert 'case "x":' in script
    assert ".job-delete" in css


async def test_delete_is_listed_in_the_keyboard_sheet(client):
    shell = (await client.get("/")).text
    assert "<kbd>x</kbd>" in shell


async def test_ui_js_polls_only_while_something_is_processing(client):
    script = (await client.get("/static/ui.js")).text
    assert '"processing"' in script
    assert "2000" in script


async def test_ui_js_has_a_clipboard_fallback(client):
    script = (await client.get("/static/ui.js")).text
    assert "execCommand" in script


async def test_ui_js_supports_pasting_text_and_images(client):
    script = (await client.get("/static/ui.js")).text
    assert 'addEventListener("paste"' in script
    assert "clipboardData" in script
    assert "createImageBitmap" in script  # clipboard images are redrawn as JPEG
    assert "timestampName" in script
    assert "PASTE_LIMIT" in script


async def test_ui_js_converts_spreadsheet_pastes_to_csv(client):
    script = (await client.get("/static/ui.js")).text
    assert "tabRows" in script
    assert 'timestampName("csv")' in script


async def test_upload_button_still_advertises_drop_and_paste(client):
    html = (await client.get("/")).text
    assert 'title="Upload a file, drop one anywhere, or paste"' in html


async def test_old_ui_js_path_still_serves_the_script(client):
    response = await client.get("/ui.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
