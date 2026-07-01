"""OpenAI embeddings for FAQ retrieval (pgvector).

A dedicated plain-OpenAI client — distinct from `agents.llm_client`, whose
client is pointed at Groq/Cerebras base URLs for chat completions. Embeddings
must hit the real OpenAI endpoint, so they use `openai_api_key` here.
"""

from __future__ import annotations

from functools import lru_cache

from loguru import logger
from openai import AsyncOpenAI

from ..config import get_settings

# Max inputs per OpenAI embeddings request. The API accepts large batches, but
# chunking keeps individual requests small/reliable and lets us log progress on
# big seeds. One request per chunk.
EMBED_BATCH_SIZE = 128


@lru_cache
def _client() -> AsyncOpenAI:
    return AsyncOpenAI(api_key=get_settings().openai_api_key)


async def embed_texts(
    texts: list[str], batch_size: int = EMBED_BATCH_SIZE
) -> list[list[float]]:
    """Embed texts in batched OpenAI calls (one request per `batch_size` chunk).

    Preserves input order. Logs per-batch progress so large seeds are monitorable.
    """
    if not texts:
        return []
    s = get_settings()
    client = _client()
    out: list[list[float]] = []
    total = len(texts)
    for start in range(0, total, batch_size):
        chunk = texts[start : start + batch_size]
        resp = await client.embeddings.create(
            model=s.embedding_model,
            dimensions=s.embedding_dim,
            input=chunk,
        )
        out.extend(d.embedding for d in resp.data)
        logger.info(
            "Embedded {}/{} (model={}, dim={})",
            len(out),
            total,
            s.embedding_model,
            s.embedding_dim,
        )
    return out


async def embed_text(text: str) -> list[float]:
    """Embed a single text. Convenience wrapper over `embed_texts`."""
    return (await embed_texts([text]))[0]
