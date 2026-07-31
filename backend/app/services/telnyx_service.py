from __future__ import annotations

import logging
from urllib.parse import urlencode
from xml.sax.saxutils import escape

import httpx

from ..config import get_settings

logger = logging.getLogger(__name__)

TELNYX_API_BASE = "https://api.telnyx.com/v2"


def _build_stream_texml(ws_url: str) -> str:
    """TeXML returned to Telnyx that opens a media stream against our WSS endpoint.

    Unlike Twilio's `<Connect><Stream>` (bidirectional by default), Telnyx's
    `<Stream>` is inbound-only unless `bidirectionalMode` is set — without it,
    the bot's outbound audio is silently dropped. No `bidirectionalCodec` is
    specified so Telnyx negotiates the best codec for the PSTN leg; the actual
    encoding is read from the `media_format.encoding` field in the start event.
    """
    # The URL goes inside an XML attribute, so it MUST be escaped: with multiple
    # query params the raw "&" between them is invalid XML and Telnyx rejects the
    # document with an application error.
    url = escape(ws_url, {'"': "&quot;"})
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Connect><Stream url="{url}" bidirectionalMode="rtp" /></Connect>'
        "</Response>"
    )


def _public_https_base() -> str:
    """Derive the public https:// base from the configured wss:// stream URL."""
    s = get_settings()
    base = s.telnyx_websocket_url.rstrip("/")
    if base.startswith("wss://"):
        return "https://" + base[len("wss://") :]
    if base.startswith("ws://"):
        return "http://" + base[len("ws://") :]
    return base


async def place_outbound_call(to_number: str, personality: str | None = None) -> str:
    """Dial `to_number` via Telnyx TeXML and stream answered audio to /ws/telnyx.

    `personality` is appended to the answer URL as a `?personality=` query param;
    the `/incoming-call-telnyx` webhook forwards it onto the stream URL so the
    pipeline picks the right voice.

    Returns the Telnyx call SID (TeXML-compat) from the API response.
    """
    s = get_settings()
    if not s.telnyx_api_key or not s.telnyx_connection_id or not s.telnyx_phone_number:
        raise RuntimeError("Telnyx credentials not configured")
    if not s.telnyx_websocket_url:
        raise RuntimeError("TELNYX_WEBSOCKET_URL not set (need a public wss:// URL for audio)")

    # `direction=outbound` tells the answer webhook this is an outbound leg so it
    # forwards the right metadata (and picks To, not From, as the user's number).
    query = urlencode(
        {k: v for k, v in {"personality": personality or "", "direction": "outbound"}.items() if v}
    )
    answer_url = _public_https_base() + "/incoming-call-telnyx?" + query
    endpoint = f"{TELNYX_API_BASE}/texml/calls/{s.telnyx_connection_id}"

    async with httpx.AsyncClient(timeout=20.0) as client:
        r = await client.post(
            endpoint,
            headers={"Authorization": f"Bearer {s.telnyx_api_key}"},
            data={"To": to_number, "From": s.telnyx_phone_number, "Url": answer_url},
        )
        r.raise_for_status()
        body = r.json()

    logger.info("Telnyx outbound response: {}", body)
    # The TeXML create-call response shape varies by endpoint/version: it may be
    # flat or nested under `data`, and the id key may be Twilio-style PascalCase
    # (`Sid`, `CallSid`) or Telnyx snake_case (`call_sid`, `call_control_id`,
    # `call_session_id`). Scan both levels for the first plausible id rather than
    # guessing one name.
    data = body.get("data", body) if isinstance(body, dict) else {}
    candidates = (
        "sid",
        "Sid",
        "CallSid",
        "call_sid",
        "call_control_id",
        "call_leg_id",
        "call_session_id",
    )
    for source in (data, body):
        if not isinstance(source, dict):
            continue
        for key in candidates:
            value = source.get(key)
            if value:
                logger.info("Telnyx outbound SID resolved from key {!r}", key)
                return str(value)
    logger.warning(
        "Telnyx outbound: no call id found in response | keys={}",
        list(data.keys()) if isinstance(data, dict) else type(data).__name__,
    )
    return ""
