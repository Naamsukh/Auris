from __future__ import annotations

import logging

from ..config import get_settings
from ..services.moss_service import get_moss_service
from .groq_client import get_groq
from .prompts import FAQ_SYSTEM

logger = logging.getLogger(__name__)


async def handle(user_text: str) -> str:
    s = get_settings()
    moss = get_moss_service()
    try:
        snippets = await moss.query(user_text, top_k=5)
    except Exception as e:  # noqa: BLE001
        logger.warning("Moss query failed: %s", e)
        snippets = []

    context = "\n\n---\n\n".join(snippets) if snippets else "(no documents found)"
    system = FAQ_SYSTEM.format(context=context)

    client = get_groq()
    resp = await client.chat.completions.create(
        model=s.groq_model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_text},
        ],
        temperature=0.3,
    )
    return resp.choices[0].message.content or ""
