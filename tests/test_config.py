from pathlib import Path

from app.config import Settings


def test_defaults_match_spec(monkeypatch):
    for name in ("MAX_PAGES", "PAGE_MARKERS", "PARSE_PAGE_TIMEOUT", "PARSE_RPM"):
        monkeypatch.delenv(name, raising=False)
    s = Settings()
    assert (s.parse_model, s.max_pages, s.parse_concurrency) == ("parse-v5.1", 200, 20)
    assert (s.per_doc_parallelism, s.parse_retries, s.retry_backoff) == (8, 3, 1.5)
    assert (s.page_timeout, s.parse_rpm, s.page_markers) == (120.0, 500, True)
    assert (s.data_dir, s.port) == (Path("/data"), 8000)
    assert (s.transcribe_model, s.transcribe_language) == ("cohere-transcribe-2.0", "auto")
    assert s.audio_max_bytes == 25 * 1024 * 1024


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("MAX_PAGES", "5")
    monkeypatch.setenv("PAGE_MARKERS", "0")
    monkeypatch.setenv("PARSE_PAGE_TIMEOUT", "7")
    s = Settings()
    assert (s.max_pages, s.page_markers, s.page_timeout) == (5, False, 7.0)


def test_jobs_dir_lives_under_data_dir(tmp_path):
    assert Settings(data_dir=tmp_path).jobs_dir == tmp_path / "jobs"


def test_api_key_is_not_in_repr():
    assert "secret-value" not in repr(Settings(co_api_key="secret-value"))
