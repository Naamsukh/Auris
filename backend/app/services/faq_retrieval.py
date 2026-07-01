"""FAQ retrieval over Postgres + pgvector (replaces the old Moss service).

Embeds the query with OpenAI, then does a cosine nearest-neighbour search over
the `faqs.embedding` column. `query()` returns the same `"Q: ...\nA: ..."`
string format the Moss service used, so consumers (the voice `FaqContextInjector`
and the HTTP chat service) need no format changes.
"""

from __future__ import annotations

from loguru import logger
from sqlalchemy import select, text

from ..database import AsyncSessionLocal
from ..models import FAQ
from .embeddings import embed_text


class FaqRetrievalService:
    async def query(self, query_text: str, top_k: int = 5) -> list[str]:
        """Return the top_k FAQs most similar to `query_text`, formatted as
        `"Q: <question>\nA: <answer>"` strings (Moss-compatible)."""
        qvec = await embed_text(query_text)
        async with AsyncSessionLocal() as s:
            rows = (
                await s.execute(
                    select(FAQ.question, FAQ.answer)
                    .where(FAQ.embedding.is_not(None))
                    .order_by(FAQ.embedding.cosine_distance(qvec))
                    .limit(top_k)
                )
            ).all()
        return [f"Q: {q}\nA: {a}" for q, a in rows]

    async def ping(self) -> bool:
        """Confirm the DB is reachable and the pgvector extension is installed."""
        try:
            async with AsyncSessionLocal() as s:
                ok = (
                    await s.execute(
                        text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                    )
                ).first()
            return ok is not None
        except Exception as e:  # noqa: BLE001
            logger.warning("FAQ retrieval ping failed: {}", e)
            return False


_singleton: FaqRetrievalService | None = None


def get_faq_retrieval_service() -> FaqRetrievalService:
    global _singleton
    if _singleton is None:
        _singleton = FaqRetrievalService()
    return _singleton
