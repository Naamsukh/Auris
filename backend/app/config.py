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

    # No single phone number: each property carries its own, assigned by an
    # operator, and that number is what routes an inbound call to a tenant.
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_websocket_url: str = ""

    telnyx_api_key: str = ""
    telnyx_connection_id: str = ""
    telnyx_websocket_url: str = ""
    # Ed25519 public key from the Telnyx portal, used to verify webhook
    # signatures. TeXML applications aren't signed that way, so a shared secret in
    # the webhook URL is the documented fallback — weaker, and only used when no
    # public key is configured.
    telnyx_public_key: str = ""
    telnyx_webhook_secret: str = ""

    backend_url: str = "http://localhost:8000"
    # Public HTTPS origin of this backend. Provider webhook signatures are computed
    # over the URL the provider dialed, which is not the URL the app sees behind
    # ngrok or a load balancer — and client-supplied X-Forwarded-* headers are not
    # trustworthy input for a signature check, so the canonical base is configured.
    app_base_url: str = "http://localhost:8000"
    # Public origin of the admin panel: the CORS allowlist and the OAuth redirect.
    panel_base_url: str = "http://localhost:3000"

    # ----- Apaleo Connect (OAuth 2.0 authorization code + OIDC) -----
    apaleo_client_id: str = ""
    apaleo_client_secret: str = ""
    apaleo_identity_url: str = "https://identity.apaleo.com"
    apaleo_api_url: str = "https://api.apaleo.com"

    # Fernet key(s) protecting stored Apaleo refresh tokens. Comma-separated to
    # allow rotation: the first key encrypts, every key can decrypt.
    token_encryption_key: str = ""
    # Signs our own session cookies and the short-lived call tokens.
    session_jwt_secret: str = ""
    # Shared between the admin panel's server side and this backend, so only the
    # panel can start an OAuth flow or exchange a code.
    internal_api_key: str = ""

    @property
    def token_encryption_keys(self) -> list[str]:
        return [key.strip() for key in self.token_encryption_key.split(",") if key.strip()]

    def require_production_secrets(self) -> None:
        """Refuse to boot outside local dev with missing or trivially weak secrets.

        Every value here is what stands between one hotel's guest data and another's.
        A deployment that forgets one should fail loudly at startup rather than serve
        traffic with a signing key of "" that every attacker can guess.
        """
        if self.app_env == "local":
            return

        problems: list[str] = []
        for name, value, minimum in (
            ("SESSION_JWT_SECRET", self.session_jwt_secret, 32),
            ("OPERATOR_API_KEY", self.operator_api_key, 32),
            ("INTERNAL_API_KEY", self.internal_api_key, 32),
            ("APALEO_CLIENT_SECRET", self.apaleo_client_secret, 8),
        ):
            if not value:
                problems.append(f"{name} is not set")
            elif len(value) < minimum:
                problems.append(f"{name} is shorter than {minimum} characters")

        if not self.token_encryption_keys:
            problems.append("TOKEN_ENCRYPTION_KEY is not set")
        if not self.operator_database_url:
            # Without it, operator sessions fall back to the app role, where the
            # row-level security policies deny every cross-tenant read — so OAuth
            # installs and inbound call routing would fail with an empty result
            # rather than an error.
            problems.append("OPERATOR_DATABASE_URL is not set")
        if not self.apaleo_client_id:
            problems.append("APALEO_CLIENT_ID is not set")
        if not self.app_base_url.startswith("https://"):
            problems.append("APP_BASE_URL must be https outside local development")

        if problems:
            raise RuntimeError(
                "refusing to start with an insecure configuration: " + "; ".join(problems)
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
