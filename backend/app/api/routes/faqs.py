from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import FAQ
from ...schemas import FAQCreate, FAQOut, FAQUpdate
from ...security import require_admin_key
from ...services.moss_service import get_moss_service

router = APIRouter(prefix="/faqs", tags=["faqs"])


def _doc_text(question: str, answer: str) -> str:
    return f"Q: {question}\nA: {answer}"


def _parse_doc_text(text: str) -> tuple[str, str]:
    """Best-effort split of a Moss doc back into (question, answer).

    Handles the canonical "Q: ...\\nA: ..." form we write, and falls back to
    splitting on the first "? " for externally-seeded docs. If neither pattern
    matches, the whole text becomes the answer.
    """
    if text.startswith("Q:"):
        rest = text[2:].lstrip()
        if "\nA:" in rest:
            q, a = rest.split("\nA:", 1)
            return q.strip(), a.strip()
    sep = text.find("? ")
    if sep != -1:
        return text[: sep + 1].strip(), text[sep + 2 :].strip()
    return "(untitled)", text.strip()


class SyncResult(BaseModel):
    imported: int
    skipped: int
    total_in_moss: int


@router.post(
    "/sync-from-moss",
    response_model=SyncResult,
    dependencies=[Depends(require_admin_key)],
    summary="Import FAQs that exist in Moss but not in the DB",
)
async def sync_from_moss(db: AsyncSession = Depends(get_db)) -> SyncResult:
    moss = get_moss_service()
    try:
        moss_docs = await moss.list_all_docs()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Failed to read from Moss: {e}"
        ) from e

    res = await db.execute(select(FAQ.moss_doc_id).where(FAQ.moss_doc_id.is_not(None)))
    known_ids = {row[0] for row in res.all()}

    imported = 0
    for doc_id, text in moss_docs:
        if doc_id in known_ids:
            continue
        question, answer = _parse_doc_text(text)
        db.add(FAQ(question=question[:500], answer=answer, moss_doc_id=doc_id))
        imported += 1

    if imported:
        await db.commit()

    return SyncResult(
        imported=imported,
        skipped=len(moss_docs) - imported,
        total_in_moss=len(moss_docs),
    )


@router.get("", response_model=list[FAQOut], summary="List all FAQs")
async def list_faqs(db: AsyncSession = Depends(get_db)) -> list[FAQ]:
    res = await db.execute(select(FAQ).order_by(FAQ.created_at.desc()))
    return list(res.scalars().all())


@router.get("/{faq_id}", response_model=FAQOut, summary="Get one FAQ")
async def get_faq(faq_id: int, db: AsyncSession = Depends(get_db)) -> FAQ:
    faq = await db.get(FAQ, faq_id)
    if not faq:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FAQ not found")
    return faq


@router.post(
    "",
    response_model=FAQOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin_key)],
    summary="Create FAQ and index in Moss",
)
async def create_faq(payload: FAQCreate, db: AsyncSession = Depends(get_db)) -> FAQ:
    moss = get_moss_service()
    try:
        doc_id = await moss.upsert_doc(_doc_text(payload.question, payload.answer))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Failed to index in Moss: {e}"
        ) from e

    faq = FAQ(question=payload.question, answer=payload.answer, moss_doc_id=doc_id)
    db.add(faq)
    await db.commit()
    await db.refresh(faq)
    return faq


@router.put(
    "/{faq_id}",
    response_model=FAQOut,
    dependencies=[Depends(require_admin_key)],
    summary="Update FAQ and re-index in Moss",
)
async def update_faq(
    faq_id: int, payload: FAQUpdate, db: AsyncSession = Depends(get_db)
) -> FAQ:
    faq = await db.get(FAQ, faq_id)
    if not faq:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FAQ not found")

    moss = get_moss_service()
    try:
        new_doc_id = await moss.upsert_doc(
            _doc_text(payload.question, payload.answer), doc_id=faq.moss_doc_id
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Failed to re-index in Moss: {e}"
        ) from e

    faq.question = payload.question
    faq.answer = payload.answer
    faq.moss_doc_id = new_doc_id
    await db.commit()
    await db.refresh(faq)
    return faq


@router.delete(
    "/{faq_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin_key)],
    summary="Delete FAQ and remove from Moss",
)
async def delete_faq(faq_id: int, db: AsyncSession = Depends(get_db)) -> None:
    faq = await db.get(FAQ, faq_id)
    if not faq:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FAQ not found")

    if faq.moss_doc_id:
        try:
            await get_moss_service().delete_doc(faq.moss_doc_id)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, f"Failed to remove from Moss: {e}"
            ) from e

    await db.delete(faq)
    await db.commit()
