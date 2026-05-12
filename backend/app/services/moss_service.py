"""Wrapper around the official Moss Python SDK (`moss` on PyPI).

API used here matches `examples/python/comprehensive_sample.py` in
github.com/usemoss/moss:

    from moss import MossClient, MutationOptions, QueryOptions
    client = MossClient(project_id, project_key)
    await client.create_index(name, [], model=...)
    await client.add_docs(name, [{"id": ..., "text": ...}], MutationOptions(upsert=True))
    await client.delete_docs(name, [doc_id])
    await client.load_index(name)
    results = await client.query(name, text, QueryOptions(top_k=5))
    for r in results.docs: r.id, r.text, r.score
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from ..config import get_settings

logger = logging.getLogger(__name__)


class MossService:
    def __init__(self) -> None:
        self._settings = get_settings()
        self._client: Any | None = None
        self._index_loaded = False

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                from moss import MossClient  # type: ignore[import-not-found]
            except ImportError as e:
                raise RuntimeError(
                    "moss package not installed. Run `uv sync` to install dependencies."
                ) from e
            self._client = MossClient(
                project_id=self._settings.moss_project_id,
                project_key=self._settings.moss_project_key,
            )
        return self._client

    async def ensure_index(self) -> None:
        """Idempotently ensure the configured index exists and is loaded."""
        client = self._get_client()
        try:
            await client.create_index(self._settings.moss_index_name, [])
        except Exception as e:  # noqa: BLE001
            logger.debug("create_index ignored (likely exists): %s", e)
        if not self._index_loaded:
            await client.load_index(self._settings.moss_index_name)
            self._index_loaded = True

    async def upsert_doc(self, text: str, doc_id: str | None = None) -> str:
        from moss import DocumentInfo, MutationOptions  # type: ignore[import-not-found]

        client = self._get_client()
        await self.ensure_index()
        doc_id = doc_id or str(uuid.uuid4())
        await client.add_docs(
            self._settings.moss_index_name,
            [DocumentInfo(id=doc_id, text=text)],
            MutationOptions(upsert=True),
        )
        # Reload so freshly added docs become queryable.
        await client.load_index(self._settings.moss_index_name)
        return doc_id

    async def list_all_docs(self) -> list[tuple[str, str]]:
        """Return all (doc_id, text) pairs in the configured index."""
        from moss import GetDocumentsOptions  # type: ignore[import-not-found]

        client = self._get_client()
        await self.ensure_index()
        docs = await client.get_docs(
            self._settings.moss_index_name, GetDocumentsOptions()
        )
        return [(d.id, getattr(d, "text", "") or "") for d in docs]

    async def delete_doc(self, doc_id: str) -> None:
        client = self._get_client()
        await client.delete_docs(self._settings.moss_index_name, [doc_id])
        await client.load_index(self._settings.moss_index_name)

    async def query(self, text: str, top_k: int = 5) -> list[str]:
        from moss import QueryOptions  # type: ignore[import-not-found]

        client = self._get_client()
        await self.ensure_index()
        results = await client.query(
            self._settings.moss_index_name, text, QueryOptions(top_k=top_k)
        )
        docs = getattr(results, "docs", None) or []
        return [getattr(d, "text", "") for d in docs if getattr(d, "text", "")]

    async def ping(self) -> bool:
        try:
            await self.ensure_index()
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning("Moss ping failed: %s", e)
            return False


_singleton: MossService | None = None


def get_moss_service() -> MossService:
    global _singleton
    if _singleton is None:
        _singleton = MossService()
    return _singleton
