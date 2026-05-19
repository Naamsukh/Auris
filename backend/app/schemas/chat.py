from typing import Literal

from pydantic import BaseModel


class ChatMessage(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str


class OutboundCallRequest(BaseModel):
    to_number: str
    provider: Literal["twilio", "telnyx"] = "telnyx"
