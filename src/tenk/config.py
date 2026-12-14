"""Runtime settings, read from environment variables (or a local .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    # SEC EDGAR requires a descriptive User-Agent with a real contact address:
    # https://www.sec.gov/os/accessing-edgar-data . There is deliberately no default.
    sec_user_agent: str = Field(default="", description="e.g. 'my-app you@example.com'")
    # EDGAR allows at most 10 requests/second; we stay well below that.
    sec_max_rps: float = 5.0

    database_url: str = "postgresql://rag:rag@localhost:5432/rag"
    data_dir: Path = Path("data")
    web_dir: Path = Path("web/dist")  # the built demo UI, served at /

    # Arctic-embed-xs: 384-d, 512-token window, close to bge-small-en-v1.5 on MTEB retrieval
    # but 2.2x faster on CPU (measured on 10-K chunks), which matters for indexing ~110K
    # chunks per chunker on a small box and for query latency on the demo server.
    embedding_model: str = "snowflake/snowflake-arctic-embed-xs"
    embedding_dim: int = 384
    # Threads for the ONNX models (embedding, reranker). 0: the container's CPU quota, since
    # a container usually sees every host core and oversubscribing a small quota is slow.
    onnx_threads: int = 0

    # Public demo limits (the API server only; CLI evaluation runs are not capped).
    daily_budget_usd: float = 2.0  # Claude spend per UTC day; cached answers stay free
    rate_limit_per_minute: int = 5  # questions per client; 0 turns a limit off
    rate_limit_per_day: int = 40
    voice_rate_limit_per_day: int = 20  # POST /api/voice/ask per client, on top of the above
    # OpenAI Realtime voice (POST /api/voice/session). Off unless enabled and a key is set;
    # otherwise the page uses the browser's own speech.
    openai_api_key: SecretStr = Field(default=SecretStr(""), validation_alias="TENK_OPENAI_API_KEY")
    voice_realtime_enabled: bool = False
    voice_realtime_model: str = "gpt-realtime-mini"
    voice_realtime_voice: str = "marin"
    # Retell web calls (same endpoint, tried first). Off unless enabled with a key and agent ID.
    retell_api_key: SecretStr = Field(default=SecretStr(""), validation_alias="TENK_RETELL_API_KEY")
    retell_agent_id: str = Field(default="", validation_alias="TENK_RETELL_AGENT_ID")
    voice_retell_enabled: bool = False
    voice_sessions_per_ip_per_day: int = 3
    voice_sessions_per_day: int = 40
    voice_max_seconds: int = 120
    # Retrievals (embedding + rerank, CPU-bound) running at once; others wait up to
    # queue_seconds for a slot, then get a "busy" reply. Cached retrievals and answer
    # generation (network-bound) don't take a slot.
    max_concurrent_questions: int = 2
    queue_seconds: float = 20.0
    # Header carrying the client address when behind a proxy: X-Real-IP on Railway. For
    # X-Forwarded-For the last hop is used, the one the proxy appended. Empty: socket peer.
    # Per-client limits are for fairness; the daily budget is the hard backstop either way.
    client_ip_header: str = ""

    # Where `tenk bootstrap` fetches a prebuilt index from when the database is empty.
    snapshot_url: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
