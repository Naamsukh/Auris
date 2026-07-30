import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Call(Base):
    """One row per phone call, written at call start and finalized on hang-up.

    Tracks direction (inbound/outbound), provider (twilio/telnyx), the user's
    phone number, the end-of-call caller context snapshot, how many bookings the
    call produced, and start/end timestamps.
    """

    __tablename__ = "calls"
    __table_args__ = (Index("ix_calls_tenant_property", "tenant_id", "property_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Provider call id when available, otherwise a generated UUID. Shared with
    # call_transcripts.call_sid and bookings.call_sid so a call ties together.
    call_sid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # Internal per-call correlation id (same value bound via logger.contextualize
    # in voice_pipeline.py), so a `calls` row can be traced back to its log lines
    # via `grep call:<id>` without needing the provider's call_sid.
    call_id: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)  # twilio | telnyx
    direction: Mapped[str] = mapped_column(String(16), nullable=False)  # inbound | outbound
    # The user's number: caller for inbound, dialed party for outbound.
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    caller_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Full turn-by-turn transcript, rendered from call_transcripts at hangup.
    full_transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    booking_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
