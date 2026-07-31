from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from ...models import Booking
from ...schemas import BookingOut, Page
from ...security import CurrentProperty, TenantDb, require_session

router = APIRouter(prefix="/bookings", tags=["bookings"], dependencies=[Depends(require_session)])


@router.get("", response_model=Page[BookingOut], summary="List this hotel's bookings (paginated)")
async def list_bookings(
    db: TenantDb,
    prop: CurrentProperty,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> Page[BookingOut]:
    scoped = (Booking.tenant_id == prop.tenant_id, Booking.property_id == prop.id)
    total = (
        await db.execute(select(func.count()).select_from(Booking).where(*scoped))
    ).scalar_one()
    res = await db.execute(
        select(Booking)
        .where(*scoped)
        .order_by(Booking.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return Page(items=list(res.scalars().all()), total=total, page=page, page_size=page_size)
