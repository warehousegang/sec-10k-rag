"""Runtime settings, read from environment variables (or a local .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SEC EDGAR requires a descriptive User-Agent with a real contact address:
    # https://www.sec.gov/os/accessing-edgar-data . There is deliberately no default.
    sec_user_agent: str = Field(default="", description="e.g. 'my-app you@example.com'")
    # EDGAR allows at most 10 requests/second; we stay well below that.
    sec_max_rps: float = 5.0

    database_url: str = "postgresql://rag:rag@localhost:5432/rag"
    data_dir: Path = Path("data")

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384


@lru_cache
def get_settings() -> Settings:
    return Settings()
