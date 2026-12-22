"""Runtime configuration. Names and defaults come from REQUIREMENTS.md §9."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", case_sensitive=False)

    co_api_key: SecretStr = SecretStr("")
    parse_model: str = "parse-v5.1"
    transcribe_model: str = "cohere-transcribe-2.0"
    transcribe_language: str = "auto"
    transcribe_concurrency: int = 4
    audio_max_bytes: int = 25 * 1024 * 1024
    max_pages: int = 200
    parse_concurrency: int = 20
    per_doc_parallelism: int = 8
    parse_retries: int = 3
    retry_backoff: float = 1.5
    parse_rpm: int = 500
    page_timeout: float = Field(default=120.0, validation_alias="PARSE_PAGE_TIMEOUT")
    page_markers: bool = True
    data_dir: Path = Path("/data")
    port: int = 8000

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
