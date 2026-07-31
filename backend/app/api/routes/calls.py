from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Call, CallTranscript
from ...schemas import CallOut, CallTranscriptOut, Page
from ...security import require_operator_key

router = APIRouter(prefix="/calls", tags=["calls"])


@router.get(
    "",
    response_model=Page[CallOut],
    dependencies=[Depends(require_operator_key)],
    summary="List calls (paginated, filterable)",
)
async def list_calls(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    provider: str | None = Query(None),
    direction: str | None = Query(None),
    q: str | None = Query(None, description="Matches phone number, call SID, or call ID"),
    db: AsyncSession = Depends(get_db),
) -> Page[CallOut]:
    # Filters must run server-side (not just paginate then filter client-side)
    # — otherwise a search only ever looks within whichever page happened to
    # load, silently missing matches sitting on other pages.
    conditions = []
    if provider and provider != "all":
        conditions.append(Call.provider == provider)
    if direction and direction != "all":
        conditions.append(Call.direction == direction)
    if q:
        like = f"%{q}%"
        conditions.append(
            or_(
                Call.phone_number.ilike(like),
                Call.call_sid.ilike(like),
                Call.call_id.ilike(like),
            )
        )

    count_stmt = select(func.count()).select_from(Call)
    stmt = select(Call)
    for condition in conditions:
        count_stmt = count_stmt.where(condition)
        stmt = stmt.where(condition)

    total = (await db.execute(count_stmt)).scalar_one()
    stmt = stmt.order_by(Call.started_at.desc()).offset((page - 1) * page_size).limit(page_size)
    res = await db.execute(stmt)
    items = list(res.scalars().all())
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get(
    "/{id}",
    response_model=CallOut,
    dependencies=[Depends(require_operator_key)],
    summary="Get one call",
)
async def get_call(id: int, db: AsyncSession = Depends(get_db)) -> Call:  # noqa: A002
    call = await db.get(Call, id)
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "call not found")
    return call


@router.get(
    "/{id}/transcript",
    response_model=list[CallTranscriptOut],
    dependencies=[Depends(require_operator_key)],
    summary="Get a call's turn-by-turn transcript",
)
async def get_call_transcript(
    id: int,
    db: AsyncSession = Depends(get_db),  # noqa: A002
) -> list[CallTranscript]:
    call = await db.get(Call, id)
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "call not found")
    res = await db.execute(
        select(CallTranscript)
        .where(CallTranscript.call_sid == call.call_sid)
        .order_by(CallTranscript.ts)
    )
    return list(res.scalars().all())
