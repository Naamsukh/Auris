from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from twilio.rest import Client

from ..config import get_settings

logger = logging.getLogger(__name__)


@lru_cache
def _client() -> Client:
    s = get_settings()
    return Client(s.twilio_account_sid, s.twilio_auth_token)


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


async def place_outbound_call(to_number: str, personality: str | None = None) -> str:
    """Dial `to_number` with inline TwiML that streams audio straight to /ws/twilio.

    No public TwiML webhook is needed — Twilio uses the inline `twiml=` we pass
    here. The only public URL required is the WSS endpoint for the media stream.
    `personality` is passed through as a `?personality=` query param on the
    stream URL so the pipeline picks the right voice.

    Returns the Twilio Call SID.
    """
    s = get_settings()
    if not s.twilio_account_sid or not s.twilio_phone_number:
        raise RuntimeError("Twilio credentials not configured")
    if not s.twilio_websocket_url:
        raise RuntimeError("TWILIO_WEBSOCKET_URL not set (need a public wss:// URL for audio)")

    # Outbound has no webhook (inline TwiML), so carry the call metadata the
    # pipeline needs directly on the WSS URL. The provider Call SID still comes
    # from the media-stream `start` event; here we add direction and the dialed
    # number (the "user" for an outbound call).
    query = urlencode(
        {
            k: v
            for k, v in {
                "personality": personality or "",
                "direction": "outbound",
                "peer": to_number,
            }.items()
            if v
        }
    )
    ws_url = s.twilio_websocket_url.rstrip("/") + "/ws/twilio?" + query
    twiml = _build_stream_twiml(ws_url)

    def _create() -> str:
        call = _client().calls.create(
            to=to_number,
            from_=s.twilio_phone_number,
            twiml=twiml,
        )
        return call.sid

    return await asyncio.to_thread(_create)
