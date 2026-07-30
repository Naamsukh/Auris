from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Booking
from ...schemas import BookingOut, Page
from ...security import require_operator_key

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.get(
    "",
    response_model=Page[BookingOut],
    dependencies=[Depends(require_operator_key)],
    summary="List bookings (paginated)",
)
async def list_bookings(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> Page[BookingOut]:
    total = (await db.execute(select(func.count()).select_from(Booking))).scalar_one()
    res = await db.execute(
        select(Booking)
        .order_by(Booking.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(res.scalars().all())
    return Page(items=items, total=total, page=page, page_size=page_size)
