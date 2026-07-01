"""FAQ seeding — shared by app startup and the CLI seed script.

`seed_faqs` wipe-and-reloads the `faqs` table from the canonical corpus
(`app.faq_corpus.FAQS`) with OpenAI embeddings. `seed_faqs_if_needed` runs it
only when the table has no embedded rows, so a fresh Postgres DB bootstraps
itself on first boot while existing/admin-edited data is left untouched.
"""

from __future__ import annotations

from loguru import logger
from sqlalchemy import delete, func, select

from ..database import AsyncSessionLocal
from ..faq_corpus import FAQS
from ..models import FAQ
from .embeddings import embed_texts


def _doc_text(question: str, answer: str) -> str:
    """Text embedded for retrieval — mirrors the format query() returns."""
    return f"Q: {question}\nA: {answer}"


async def count_embedded_faqs() -> int:
    async with AsyncSessionLocal() as s:
        return (
            await s.execute(
                select(func.count()).select_from(FAQ).where(FAQ.embedding.is_not(None))
            )
        ).scalar_one()


async def seed_faqs() -> int:
    """Wipe the faqs table and reload it from the corpus with batched embeddings.

    Idempotent — safe to re-run; fully replaces the table. Returns row count.
    """
    logger.info("FAQ seed starting | corpus={} | embedding (batched)...", len(FAQS))
    texts = [_doc_text(q, a) for _code, q, a in FAQS]
    vectors = await embed_texts(texts)
    async with AsyncSessionLocal() as s:
        await s.execute(delete(FAQ))
        for (_code, question, answer), vec in zip(FAQS, vectors, strict=True):
            s.add(FAQ(question=question[:500], answer=answer, embedding=vec))
        await s.commit()
    logger.info("FAQ seed complete | inserted={}", len(FAQS))
    return len(FAQS)


async def seed_faqs_if_needed() -> int:
    """Seed only when no embedded FAQs exist. Returns rows inserted (0 if skipped)."""
    existing = await count_embedded_faqs()
    if existing > 0:
        logger.info("FAQ seed skipped | {} embedded FAQ(s) already present", existing)
        return 0
    logger.info("No embedded FAQs found — running initial seed")
    return await seed_faqs()
