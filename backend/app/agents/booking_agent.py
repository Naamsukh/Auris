from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database import AsyncSessionLocal
from ..models import Booking
from .groq_client import get_groq
from .prompts import BOOKING_SYSTEM

logger = logging.getLogger(__name__)


@dataclass
class BookingState:
    active: bool = False
    completed: bool = False
    booking_id: int | None = None
    history: list[dict] = field(default_factory=list)


def new_state() -> BookingState:
    return BookingState()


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


async def _persist(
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


async def handle(
    user_text: str,
    state: BookingState,
    full_history: list[dict],
    *,
    caller_phone: str | None = None,
    call_sid: str | None = None,
) -> str:
    state.active = True
    s = get_settings()
    today = datetime.now(UTC).strftime("%A, %B %d, %Y")
    system = BOOKING_SYSTEM.format(today=today)

    msgs: list[dict] = [{"role": "system", "content": system}]
    for m in full_history[-12:]:
        if m["role"] in ("user", "assistant"):
            msgs.append({"role": m["role"], "content": m["content"]})

    client = get_groq()
    resp = await client.chat.completions.create(
        model=s.groq_model,
        messages=msgs,  # type: ignore[arg-type]
        tools=[SUBMIT_TOOL],  # type: ignore[arg-type]
        tool_choice="auto",
        temperature=0.2,
    )
    msg = resp.choices[0].message

    if msg.tool_calls:
        call = msg.tool_calls[0]
        if call.function.name == "submit_booking":
            try:
                args = json.loads(call.function.arguments)
                requested_dt = datetime.fromisoformat(args["datetime_iso"])
                if requested_dt.tzinfo is None:
                    requested_dt = requested_dt.replace(tzinfo=UTC)
                booking_id = await _persist(
                    args["name"],
                    requested_dt,
                    args["reason"],
                    caller_phone=caller_phone,
                    call_sid=call_sid,
                )
                state.completed = True
                state.booking_id = booking_id
                return (
                    f"Booked. Confirmation #{booking_id} for {args['name']} on "
                    f"{requested_dt.strftime('%A, %B %d at %-I:%M %p UTC')}. "
                    "Is there anything else I can help you with?"
                )
            except (KeyError, ValueError) as e:
                logger.warning("submit_booking failed to parse: %s", e)
                return "Sorry, I had trouble saving that. Could you confirm the date and time?"

    return msg.content or "Could you tell me a bit more about what you'd like to book?"
