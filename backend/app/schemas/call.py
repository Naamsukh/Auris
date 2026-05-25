from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    call_sid: str
    provider: str
    direction: str
    phone_number: str | None
    caller_context: str | None
    booking_count: int
    started_at: datetime
    ended_at: datetime | None
