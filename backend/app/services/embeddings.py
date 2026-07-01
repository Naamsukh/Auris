"""OpenAI embeddings for FAQ retrieval (pgvector).

A dedicated plain-OpenAI client — distinct from `agents.llm_client`, whose
client is pointed at Groq/Cerebras base URLs for chat completions. Embeddings
must hit the real OpenAI endpoint, so they use `openai_api_key` here.
"""

from __future__ import annotations

from functools import lru_cache

from openai import AsyncOpenAI

from ..config import get_settings


@lru_cache
def _client() -> AsyncOpenAI:
    return AsyncOpenAI(api_key=get_settings().openai_api_key)


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed a batch of texts in a single OpenAI call. Preserves input order."""
    if not texts:
        return []
    s = get_settings()
    resp = await _client().embeddings.create(
        model=s.embedding_model,
        dimensions=s.embedding_dim,
        input=texts,
    )
    return [d.embedding for d in resp.data]


async def embed_text(text: str) -> list[float]:
    """Embed a single text. Convenience wrapper over `embed_texts`."""
    return (await embed_texts([text]))[0]
