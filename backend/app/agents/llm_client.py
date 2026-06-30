from functools import lru_cache

from groq import AsyncGroq
from loguru import logger
from openai import AsyncOpenAI

from ..config import get_settings

# Cerebras exposes an OpenAI-compatible chat-completions API.
CEREBRAS_BASE_URL = "https://api.cerebras.ai/v1"


@lru_cache
def _client_for(provider: str) -> AsyncGroq | AsyncOpenAI:
    """Cached async client for a provider. Both expose `.chat.completions.create`."""
    s = get_settings()
    if provider == "cerebras":
        return AsyncOpenAI(api_key=s.cerebras_api_key, base_url=CEREBRAS_BASE_URL)
    return AsyncGroq(api_key=s.groq_api_key)


def model_for(provider: str) -> str:
    s = get_settings()
    return s.cerebras_model if provider == "cerebras" else s.groq_model


def api_key_for(provider: str) -> str:
    s = get_settings()
    return s.cerebras_api_key if provider == "cerebras" else s.groq_api_key


def provider_order() -> list[str]:
    """Active provider first, then the configured fallback (deduped, "none" dropped)."""
    s = get_settings()
    order: list[str] = []
    for p in (s.llm_provider, s.llm_fallback_provider):
        if p and p != "none" and p not in order:
            order.append(p)
    return order


def voice_provider() -> str:
    """First provider in order with an API key set — used by the voice pipeline,
    which builds a single LLM service at startup (no per-request failover)."""
    for p in provider_order():
        if api_key_for(p):
            return p
    return get_settings().llm_provider


async def create_chat_completion(**kwargs):
    """Chat completion with environment-driven provider fallback.

    Tries each provider in `provider_order()` that has an API key, injecting the
    provider's model id and (for gpt-oss/reasoning models only) reasoning_effort.
    Falls through to the next provider on any error; re-raises the last error if
    all providers fail.
    """
    s = get_settings()
    last_exc: Exception | None = None
    attempted: list[str] = []
    for provider in provider_order():
        if not api_key_for(provider):
            continue
        attempted.append(provider)
        model = model_for(provider)
        call_kwargs = dict(kwargs, model=model)
        # reasoning_effort is only valid for gpt-oss / reasoning models; other
        # models (llama-*, gemma-*) reject it.
        if "gpt-oss" in model:
            call_kwargs.setdefault("reasoning_effort", s.groq_reasoning_effort)
        else:
            call_kwargs.pop("reasoning_effort", None)
        try:
            return await _client_for(provider).chat.completions.create(**call_kwargs)
        except Exception as e:  # noqa: BLE001 — try the next provider
            last_exc = e
            logger.warning(
                "LLM provider '{}' (model={}) failed, trying fallback: {}",
                provider,
                model,
                e,
            )
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(
        f"No LLM provider available — set an API key for one of {provider_order()}"
    )
