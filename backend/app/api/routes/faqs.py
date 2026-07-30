from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import FAQ
from ...schemas import FAQCreate, FAQOut, FAQUpdate, Page
from ...security import require_operator_key
from ...services.embeddings import embed_text

router = APIRouter(prefix="/faqs", tags=["faqs"])


def _doc_text(question: str, answer: str) -> str:
    """Text embedded for retrieval — mirrors the format query() returns."""
    return f"Q: {question}\nA: {answer}"


@router.get("", response_model=Page[FAQOut], summary="List FAQs (paginated)")
async def list_faqs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> Page[FAQOut]:
    total = (await db.execute(select(func.count()).select_from(FAQ))).scalar_one()
    res = await db.execute(
        select(FAQ)
        .order_by(FAQ.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(res.scalars().all())
    return Page(items=items, total=total, page=page, page_size=page_size)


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
    dependencies=[Depends(require_operator_key)],
    summary="Create FAQ and embed for pgvector retrieval",
)
async def create_faq(payload: FAQCreate, db: AsyncSession = Depends(get_db)) -> FAQ:
    try:
        embedding = await embed_text(_doc_text(payload.question, payload.answer))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Failed to embed FAQ: {e}"
        ) from e

    faq = FAQ(question=payload.question, answer=payload.answer, embedding=embedding)
    db.add(faq)
    await db.commit()
    await db.refresh(faq)
    return faq


@router.put(
    "/{faq_id}",
    response_model=FAQOut,
    dependencies=[Depends(require_operator_key)],
    summary="Update FAQ and re-embed for pgvector retrieval",
)
async def update_faq(
    faq_id: int, payload: FAQUpdate, db: AsyncSession = Depends(get_db)
) -> FAQ:
    faq = await db.get(FAQ, faq_id)
    if not faq:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FAQ not found")

    try:
        embedding = await embed_text(_doc_text(payload.question, payload.answer))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Failed to embed FAQ: {e}"
        ) from e

    faq.question = payload.question
    faq.answer = payload.answer
    faq.embedding = embedding
    await db.commit()
    await db.refresh(faq)
    return faq


@router.delete(
    "/{faq_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_operator_key)],
    summary="Delete FAQ",
)
async def delete_faq(faq_id: int, db: AsyncSession = Depends(get_db)) -> None:
    faq = await db.get(FAQ, faq_id)
    if not faq:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FAQ not found")

    await db.delete(faq)
    await db.commit()
