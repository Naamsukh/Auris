"""Seed all FAQs (with OpenAI embeddings) into Postgres + pgvector.

The one-time migration off Moss: reads the canonical corpus from
`manual_faqs.FAQS`, embeds every entry via OpenAI, and wipe-and-reloads the
`faqs` table. Talks to the DB directly (no running server needed), so it's safe
to run on a dev server. Idempotent — re-running fully replaces the table.

Reads DATABASE_URL / OPENAI_API_KEY / EMBEDDING_MODEL from the repo-root .env.

Usage (from repo root):
    uv run python backend/scripts/seed_faqs_pg.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        else:
            hash_idx = value.find(" #")
            if hash_idx != -1:
                value = value[:hash_idx].rstrip()
        os.environ.setdefault(key, value)


async def main() -> int:
    load_dotenv(REPO_ROOT / ".env")

    # Imported after .env is loaded so settings pick up DATABASE_URL / keys.
    from app.database import AsyncSessionLocal, init_db  # noqa: E402
    from app.models import FAQ  # noqa: E402
    from app.services.embeddings import embed_texts  # noqa: E402
    from manual_faqs import FAQS  # type: ignore[import-not-found]  # noqa: E402
    from sqlalchemy import delete  # noqa: E402

    if not os.environ.get("OPENAI_API_KEY"):
        print("ERROR: OPENAI_API_KEY missing from .env / environment", file=sys.stderr)
        return 2

    # Ensure schema + pgvector extension + HNSW index exist.
    await init_db()

    def doc_text(question: str, answer: str) -> str:
        return f"Q: {question}\nA: {answer}"

    print(f"Embedding {len(FAQS)} FAQ(s) via OpenAI...")
    texts = [doc_text(q, a) for _code, q, a in FAQS]
    vectors = await embed_texts(texts)
    if len(vectors) != len(FAQS):
        print(
            f"ERROR: embedding count mismatch ({len(vectors)} != {len(FAQS)})",
            file=sys.stderr,
        )
        return 1

    async with AsyncSessionLocal() as s:
        await s.execute(delete(FAQ))  # wipe-and-reload for idempotency
        for (_code, question, answer), vec in zip(FAQS, vectors, strict=True):
            s.add(FAQ(question=question[:500], answer=answer, embedding=vec))
        await s.commit()

    print(f"Done. created={len(FAQS)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
