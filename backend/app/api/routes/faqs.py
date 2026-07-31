from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select

from ...models import FAQ
from ...schemas import FAQCreate, FAQOut, FAQUpdate, Page
from ...security import CurrentProperty, TenantDb, require_session
from ...services.embeddings import embed_text

# Every FAQ belongs to one hotel, and reading them used to need no credential at
# all — these are a hotel's own answers about its own property, so the whole
# router is behind the session now.
router = APIRouter(prefix="/faqs", tags=["faqs"], dependencies=[Depends(require_session)])


def _doc_text(question: str, answer: str) -> str:
    """Text embedded for retrieval — mirrors the format query() returns."""
    return f"Q: {question}\nA: {answer}"


async def _get_owned_faq(db, faq_id: int, prop) -> FAQ:
    """Load a FAQ belonging to this hotel, or 404.

    A filtered select rather than `db.get`, which looks up by primary key and
    would happily return another tenant's row. Reporting "not found" rather than
    "forbidden" also avoids confirming that the id exists at all.
    """
    faq = (
        await db.execute(
            select(FAQ).where(
                FAQ.id == faq_id, FAQ.tenant_id == prop.tenant_id, FAQ.property_id == prop.id
            )
        )
    ).scalar_one_or_none()
    if faq is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "FAQ not found")
    return faq


@router.get("", response_model=Page[FAQOut], summary="List this hotel's FAQs (paginated)")
async def list_faqs(
    db: TenantDb,
    prop: CurrentProperty,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> Page[FAQOut]:
    scoped = (FAQ.tenant_id == prop.tenant_id, FAQ.property_id == prop.id)
    total = (await db.execute(select(func.count()).select_from(FAQ).where(*scoped))).scalar_one()
    res = await db.execute(
        select(FAQ)
        .where(*scoped)
        .order_by(FAQ.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return Page(items=list(res.scalars().all()), total=total, page=page, page_size=page_size)


@router.get("/{faq_id}", response_model=FAQOut, summary="Get one FAQ")
async def get_faq(faq_id: int, db: TenantDb, prop: CurrentProperty) -> FAQ:
    return await _get_owned_faq(db, faq_id, prop)


@router.post(
    "",
    response_model=FAQOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create FAQ and embed for pgvector retrieval",
)
async def create_faq(payload: FAQCreate, db: TenantDb, prop: CurrentProperty) -> FAQ:
    try:
        embedding = await embed_text(_doc_text(payload.question, payload.answer))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Failed to embed FAQ: {e}") from e

    faq = FAQ(
        tenant_id=prop.tenant_id,
        property_id=prop.id,
        question=payload.question,
        answer=payload.answer,
        embedding=embedding,
    )
    db.add(faq)
    await db.commit()
    await db.refresh(faq)
    return faq


@router.put(
    "/{faq_id}",
    response_model=FAQOut,
    summary="Update FAQ and re-embed for pgvector retrieval",
)
async def update_faq(faq_id: int, payload: FAQUpdate, db: TenantDb, prop: CurrentProperty) -> FAQ:
    faq = await _get_owned_faq(db, faq_id, prop)

    try:
        embedding = await embed_text(_doc_text(payload.question, payload.answer))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Failed to embed FAQ: {e}") from e

    faq.question = payload.question
    faq.answer = payload.answer
    faq.embedding = embedding
    await db.commit()
    await db.refresh(faq)
    return faq


@router.delete("/{faq_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete FAQ")
async def delete_faq(faq_id: int, db: TenantDb, prop: CurrentProperty) -> None:
    faq = await _get_owned_faq(db, faq_id, prop)
    await db.delete(faq)
    await db.commit()
