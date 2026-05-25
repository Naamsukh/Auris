from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Call(Base):
    """One row per phone call, written at call start and finalized on hang-up.

    Tracks direction (inbound/outbound), provider (twilio/telnyx), the user's
    phone number, the end-of-call caller context snapshot, how many bookings the
    call produced, and start/end timestamps.
    """

    __tablename__ = "calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Provider call id when available, otherwise a generated UUID. Shared with
    # call_transcripts.call_sid and bookings.call_sid so a call ties together.
    call_sid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)  # twilio | telnyx
    direction: Mapped[str] = mapped_column(String(16), nullable=False)  # inbound | outbound
    # The user's number: caller for inbound, dialed party for outbound.
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    caller_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    booking_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
