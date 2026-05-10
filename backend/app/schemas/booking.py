from datetime import datetime

from pydantic import BaseModel, ConfigDict


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    caller_name: str
    caller_phone: str | None
    requested_dt: datetime
    reason: str
    call_sid: str | None
    created_at: datetime
