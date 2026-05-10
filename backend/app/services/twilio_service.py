from __future__ import annotations

import asyncio
import logging
from functools import lru_cache

from twilio.rest import Client

from ..config import get_settings

logger = logging.getLogger(__name__)


@lru_cache
def _client() -> Client:
    s = get_settings()
    return Client(s.twilio_account_sid, s.twilio_auth_token)


async def place_outbound_call(to_number: str) -> str:
    """Dial `to_number` and connect the answered call to our /twilio/inbound webhook.

    Returns the Twilio Call SID.
    """
    s = get_settings()
    if not s.twilio_account_sid or not s.twilio_phone_number:
        raise RuntimeError("Twilio credentials not configured")

    inbound_url = f"{s.twilio_websocket_url.replace('wss://', 'https://').replace('ws://', 'http://')}/twilio/inbound"

    def _create() -> str:
        call = _client().calls.create(
            to=to_number,
            from_=s.twilio_phone_number,
            url=inbound_url,
            method="POST",
        )
        return call.sid

    return await asyncio.to_thread(_create)
