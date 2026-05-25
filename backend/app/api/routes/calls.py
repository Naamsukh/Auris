from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Call
from ...schemas import CallOut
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
