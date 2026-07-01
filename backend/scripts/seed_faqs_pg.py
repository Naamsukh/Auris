"""Manually (re)seed all FAQs (with OpenAI embeddings) into Postgres + pgvector.

Wipe-and-reloads the `faqs` table from the canonical corpus. The app also
auto-seeds an empty DB on startup (see app.services.faq_seed); this script is for
forcing a full re-seed on demand. Talks to the DB directly — no running server
needed — so it's safe to run on a dev server.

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

    if not os.environ.get("OPENAI_API_KEY"):
        print("ERROR: OPENAI_API_KEY missing from .env / environment", file=sys.stderr)
        return 2

    # Imported after .env is loaded so settings pick up DATABASE_URL / keys.
    from app.database import init_db  # noqa: E402
    from app.services.faq_seed import seed_faqs  # noqa: E402

    await init_db()  # ensure schema + pgvector extension + HNSW index
    created = await seed_faqs()
    print(f"Done. created={created}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
