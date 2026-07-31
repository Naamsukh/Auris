from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select

from ...models import Call, CallTranscript
from ...schemas import CallOut, CallTranscriptOut, Page
from ...security import CurrentProperty, TenantDb, require_session

router = APIRouter(prefix="/calls", tags=["calls"], dependencies=[Depends(require_session)])


@router.get("", response_model=Page[CallOut], summary="List this hotel's calls (paginated)")
async def list_calls(
    db: TenantDb,
    prop: CurrentProperty,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    provider: str | None = Query(None),
    direction: str | None = Query(None),
    q: str | None = Query(None, description="Matches phone number, call SID, or call ID"),
) -> Page[CallOut]:
    # Filters must run server-side (not just paginate then filter client-side)
    # — otherwise a search only ever looks within whichever page happened to
    # load, silently missing matches sitting on other pages.
    conditions = [Call.tenant_id == prop.tenant_id, Call.property_id == prop.id]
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

    total = (
        await db.execute(select(func.count()).select_from(Call).where(*conditions))
    ).scalar_one()
    res = await db.execute(
        select(Call)
        .where(*conditions)
        .order_by(Call.started_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return Page(items=list(res.scalars().all()), total=total, page=page, page_size=page_size)


async def _get_owned_call(db, call_id: int, prop) -> Call:
    """Load a call belonging to this hotel, or 404.

    A filtered select, not `db.get`: a primary-key lookup ignores scoping and
    would hand back another hotel's call — including its guest transcript.
    """
    call = (
        await db.execute(
            select(Call).where(
                Call.id == call_id,
                Call.tenant_id == prop.tenant_id,
                Call.property_id == prop.id,
            )
        )
    ).scalar_one_or_none()
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "call not found")
    return call


@router.get("/{id}", response_model=CallOut, summary="Get one call")
async def get_call(id: int, db: TenantDb, prop: CurrentProperty) -> Call:  # noqa: A002
    return await _get_owned_call(db, id, prop)


@router.get(
    "/{id}/transcript",
    response_model=list[CallTranscriptOut],
    summary="Get a call's turn-by-turn transcript",
)
async def get_call_transcript(
    id: int,  # noqa: A002
    db: TenantDb,
    prop: CurrentProperty,
) -> list[CallTranscript]:
    call = await _get_owned_call(db, id, prop)
    res = await db.execute(
        select(CallTranscript)
        .where(
            CallTranscript.call_sid == call.call_sid,
            CallTranscript.tenant_id == prop.tenant_id,
        )
        .order_by(CallTranscript.ts)
    )
    return list(res.scalars().all())
