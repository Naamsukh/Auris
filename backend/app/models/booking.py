from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(primary_key=True)
    caller_name: Mapped[str] = mapped_column(String(200), nullable=False)
    caller_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    requested_dt: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    call_sid: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Compact snapshot of what the agent learned about the caller during the
    # call (running summary + recent turns), written at end of call. Lets a
    # human reviewing the booking see the full conversation context.
    caller_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
