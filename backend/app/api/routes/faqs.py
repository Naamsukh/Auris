from fastapi import APIRouter, Depends, HTTPException, status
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
