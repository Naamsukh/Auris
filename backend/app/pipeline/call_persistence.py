"""Database persistence helpers for call lifecycle events and transcripts."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from loguru import logger
from sqlalchemy import func, select, update

from ..models import Booking, Call, CallTranscript
from ..tenancy import tenant_session

# Every write here happens outside a request, so each one opens its own
# tenant-scoped session: that is what puts the tenant stamp on the transaction,
# and the tenant_id columns are NOT NULL besides.


async def record_transcript(
    call_sid: str, role: str, text: str, caller: str | None, *, tenant_id: uuid.UUID
) -> None:
    async with tenant_session(tenant_id) as s:
        s.add(
            CallTranscript(
                tenant_id=tenant_id,
                call_sid=call_sid,
                caller_number=caller,
                role=role,
                text=text,
            )
        )
        await s.commit()


async def record_call_start(
    call_sid: str,
    call_id: str,
    provider: str,
    direction: str,
    phone_number: str | None,
    *,
    tenant_id: uuid.UUID,
    property_id: uuid.UUID,
) -> None:
    """Insert a `calls` row at the start of a call. Best-effort — never stops the call."""
    try:
        async with tenant_session(tenant_id) as s:
            s.add(
                Call(
                    tenant_id=tenant_id,
                    property_id=property_id,
                    call_sid=call_sid,
                    call_id=call_id,
                    provider=provider,
                    direction=direction,
                    phone_number=phone_number,
                )
            )
            await s.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to record call start | call_sid={}", call_sid)


async def finalize_call(call_sid: str, context_text: str, *, tenant_id: uuid.UUID) -> None:
    """Write the context snapshot to this call's booking(s) and `calls` row,
    stamp the end time, record the booking count, and render the full
    turn-by-turn transcript from `call_transcripts` onto the `calls` row."""
    if not call_sid or call_sid == "unknown":
        return

    context_text = context_text.strip()
    async with tenant_session(tenant_id) as s:
        booking_count = (
            await s.execute(
                select(func.count())
                .select_from(Booking)
                .where(Booking.call_sid == call_sid, Booking.tenant_id == tenant_id)
            )
        ).scalar_one()

        if context_text:
            booked = await s.execute(
                update(Booking)
                .where(Booking.call_sid == call_sid, Booking.tenant_id == tenant_id)
                .values(caller_context=context_text)
            )
            logger.info(
                "Saved caller_context to {} booking(s) | call_sid={}", booked.rowcount, call_sid
            )

        turns = (
            (
                await s.execute(
                    select(CallTranscript)
                    .where(
                        CallTranscript.call_sid == call_sid,
                        CallTranscript.tenant_id == tenant_id,
                    )
                    .order_by(CallTranscript.ts)
                )
            )
            .scalars()
            .all()
        )
        full_transcript = "\n".join(f"{t.role}: {t.text}" for t in turns)

        await s.execute(
            update(Call)
            .where(Call.call_sid == call_sid, Call.tenant_id == tenant_id)
            .values(
                ended_at=datetime.now(UTC),
                booking_count=booking_count,
                caller_context=context_text or None,
                full_transcript=full_transcript or None,
            )
        )
        await s.commit()
        logger.info("Finalized call | call_sid={} | bookings={}", call_sid, booking_count)


def serialize_caller_context(messages: list) -> str:
    """Render the LLM context as a compact caller-context snapshot.

    Skips the root system prompt (index 0) and any other system messages
    (retrieval injections), keeping user/assistant turns only.
    """
    lines: list[str] = []
    for i, msg in enumerate(messages):
        role = msg.get("role") if isinstance(msg, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if i == 0 or role == "system" or not isinstance(content, str) or not content.strip():
            continue
        lines.append(f"{role}: {content.strip()}")
    return "\n".join(lines)
