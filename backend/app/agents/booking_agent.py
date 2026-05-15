from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..database import AsyncSessionLocal
from ..models import Booking

SUBMIT_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_booking",
        "description": "Persist the booking once name, datetime, and reason are all collected.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Caller's full name."},
                "datetime_iso": {
                    "type": "string",
                    "description": "Requested meeting time in ISO 8601 (UTC if no tz given).",
                },
                "reason": {"type": "string", "description": "Reason for the meeting."},
            },
            "required": ["name", "datetime_iso", "reason"],
        },
    },
}


async def persist_booking(
    name: str,
    requested_dt: datetime,
    reason: str,
    *,
    caller_phone: str | None = None,
    call_sid: str | None = None,
    session: AsyncSession | None = None,
) -> int:
    async def _do(s: AsyncSession) -> int:
        booking = Booking(
            caller_name=name,
            caller_phone=caller_phone,
            requested_dt=requested_dt,
            reason=reason,
            call_sid=call_sid,
        )
        s.add(booking)
        await s.commit()
        await s.refresh(booking)
        return booking.id

    if session is not None:
        return await _do(session)
    async with AsyncSessionLocal() as s:
        return await _do(s)
