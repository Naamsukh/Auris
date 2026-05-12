from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...database import get_db
from ...models import Booking
from ...schemas import BookingOut
from ...security import require_admin_key

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.get(
    "",
    response_model=list[BookingOut],
    dependencies=[Depends(require_admin_key)],
    summary="List all bookings",
)
async def list_bookings(db: AsyncSession = Depends(get_db)) -> list[Booking]:
    res = await db.execute(select(Booking).order_by(Booking.created_at.desc()))
    return list(res.scalars().all())
