from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Call, CallTranscript
from ...schemas import CallOut, CallTranscriptOut
from ...security import require_admin_key

router = APIRouter(prefix="/calls", tags=["calls"])


@router.get(
    "",
    response_model=list[CallOut],
    dependencies=[Depends(require_admin_key)],
    summary="List all calls",
)
async def list_calls(db: AsyncSession = Depends(get_db)) -> list[Call]:
    res = await db.execute(select(Call).order_by(Call.started_at.desc()))
    return list(res.scalars().all())


@router.get(
    "/{id}",
    response_model=CallOut,
    dependencies=[Depends(require_admin_key)],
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
    dependencies=[Depends(require_admin_key)],
    summary="Get a call's turn-by-turn transcript",
)
async def get_call_transcript(
    id: int, db: AsyncSession = Depends(get_db)  # noqa: A002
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
