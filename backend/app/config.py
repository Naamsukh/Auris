from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: Literal["local", "dev", "prod"] = "local"
    app_port: int = 8000

    # Guards the operator endpoints (our own cross-tenant tooling). Empty by
    # default so a deployment that forgets to set it rejects every request rather
    # than accepting a well-known one.
    operator_api_key: str = ""

    # Three database roles, one database:
    #   database_url            — the app's own role (`auris_app`). Non-owner, so
    #                             row-level security policies actually apply to it.
    #   operator_database_url   — `auris_operator`, for the cross-tenant lookups the
    #                             app can't do as a tenant (OAuth install, routing an
    #                             inbound number to its property, token refresh).
    #                             Falls back to database_url when unset.
    #   migrations_database_url — the table owner (`auris`), used only by Alembic.
    database_url: str = "postgresql+asyncpg://auris_app:auris_app@localhost:5432/auris"
    operator_database_url: str = ""
    migrations_database_url: str = ""

    # Active LLM provider. Both Groq and Cerebras expose an OpenAI-compatible
    # chat-completions API, so call sites stay provider-agnostic via the
    # llm_model / llm_api_key helpers below.
    llm_provider: Literal["groq", "cerebras"] = "cerebras"
    # Provider to fall back to when the primary errors (e.g. Cerebras 5xx/429).
    # Set "none" to disable fallback. Only providers with an API key are tried.
    llm_fallback_provider: Literal["groq", "cerebras", "none"] = "groq"

    groq_api_key: str = ""
    # gpt-oss-120b is MoE (~5B active params): faster tokens/sec than
    # llama-3.3-70b on Groq AND far more reliable at native tool calls, which
    # llama-3.3-70b frequently botches ("Failed to call a function").
    groq_model: str = "openai/gpt-oss-120b"
    # reasoning_effort for gpt-oss models. "low" keeps reasoning tokens tiny
    # (~10-40) so every turn stays low-latency for voice while still emitting
    # well-formed tool calls. Ignored for non-reasoning models (e.g. llama, gemma).
    groq_reasoning_effort: Literal["low", "medium", "high"] = "low"

    cerebras_api_key: str = ""
    cerebras_model: str = "gemma-4-31b"

    # OpenAI — used for FAQ embeddings (pgvector retrieval). text-embedding-3-small
    # is natively 1536 dims, which stays under pgvector's 2000-dim ANN-index limit
    # so an HNSW index can be built for fast approximate nearest-neighbour search.
    openai_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536

    deepgram_api_key: str = ""

    elevenlabs_api_key: str = ""

    cartesia_api_key: str = ""

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    twilio_websocket_url: str = ""

    telnyx_api_key: str = ""
    telnyx_connection_id: str = ""
    telnyx_phone_number: str = ""
    telnyx_websocket_url: str = ""

    backend_url: str = "http://localhost:8000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
