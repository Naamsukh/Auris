from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from xml.sax.saxutils import escape

from twilio.rest import Client

from ..config import get_settings
from ..models.tenant import Property
from . import call_tokens

logger = logging.getLogger(__name__)


@lru_cache
def _client() -> Client:
    s = get_settings()
    return Client(s.twilio_account_sid, s.twilio_auth_token)


def _build_reject_twiml() -> str:
    """Hang up on a call to a number no hotel owns.

    The alternative — answering with some default hotel's agent — would greet a
    stranger as a customer and file the conversation in that customer's account.
    """
    return '<?xml version="1.0" encoding="UTF-8"?><Response><Reject reason="rejected" /></Response>'


def _build_stream_twiml(ws_url: str) -> str:
    # Escape the URL for the XML attribute — with multiple query params the raw
    # "&" between them would otherwise make the TwiML malformed.
    url = escape(ws_url, {'"': "&quot;"})
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Connect><Stream url="{url}" /></Connect>'
        "</Response>"
    )


async def place_outbound_call(
    to_number: str, prop: Property, *, personality: str | None = None
) -> str:
    """Dial `to_number` from `prop`'s own number, streaming audio to /ws/twilio.

    No public TwiML webhook is needed — Twilio uses the inline `twiml=` we pass
    here. The only public URL required is the WSS endpoint for the media stream.

    The stream URL carries a call token and nothing else: the hotel, its voice,
    and the dialed party all travel inside the signed token, so none of them can
    be substituted by anyone who sees the URL. There is no call id to bind yet —
    Twilio assigns it when the call is created — so an outbound token relies on
    its five-minute life and single use.

    Returns the Twilio Call SID.
    """
    s = get_settings()
    if not s.twilio_account_sid:
        raise RuntimeError("Twilio credentials not configured")
    if not prop.phone_number:
        raise RuntimeError("this property has no phone number assigned yet")
    if not s.twilio_websocket_url:
        raise RuntimeError("TWILIO_WEBSOCKET_URL not set (need a public wss:// URL for audio)")

    token = call_tokens.issue(
        tenant_id=prop.tenant_id,
        property_id=prop.id,
        direction="outbound",
        peer=to_number,
        personality=personality,
    )
    ws_url = f"{s.twilio_websocket_url.rstrip('/')}/ws/twilio?token={token}"
    twiml = _build_stream_twiml(ws_url)
    from_number = prop.phone_number

    def _create() -> str:
        call = _client().calls.create(
            to=to_number,
            from_=from_number,
            twiml=twiml,
        )
        return call.sid

    return await asyncio.to_thread(_create)
