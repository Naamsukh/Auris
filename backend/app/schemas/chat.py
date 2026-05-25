from typing import Literal

from pydantic import BaseModel

from ..personalities import DEFAULT_PERSONALITY


class ChatMessage(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str


class OutboundCallRequest(BaseModel):
    to_number: str
    provider: Literal["twilio", "telnyx"] = "telnyx"
    # Personality key (e.g. "grace", "jeena", "kylee"); unknown values fall back
    # to the default in get_personality.
    personality: str = DEFAULT_PERSONALITY
