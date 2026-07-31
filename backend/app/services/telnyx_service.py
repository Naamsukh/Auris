from __future__ import annotations

import logging
from urllib.parse import urlencode
from xml.sax.saxutils import escape

import httpx

from ..config import get_settings
from ..models.tenant import Property
from . import call_tokens

logger = logging.getLogger(__name__)

TELNYX_API_BASE = "https://api.telnyx.com/v2"


def _build_reject_texml() -> str:
    """Hang up on a call to a number no hotel owns."""
    return '<?xml version="1.0" encoding="UTF-8"?><Response><Reject /></Response>'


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


async def place_outbound_call(
    to_number: str, prop: Property, *, personality: str | None = None
) -> str:
    """Dial `to_number` from `prop`'s own number via Telnyx TeXML.

    The answer URL carries a call token, which the answer webhook forwards onto
    the stream URL. The hotel and the dialed party travel inside that signed
    token, so neither can be substituted by anyone who sees either URL.

    Returns the Telnyx call SID (TeXML-compat) from the API response.
    """
    s = get_settings()
    if not s.telnyx_api_key or not s.telnyx_connection_id:
        raise RuntimeError("Telnyx credentials not configured")
    if not prop.phone_number:
        raise RuntimeError("this property has no phone number assigned yet")
    if not s.telnyx_websocket_url:
        raise RuntimeError("TELNYX_WEBSOCKET_URL not set (need a public wss:// URL for audio)")

    token = call_tokens.issue(
        tenant_id=prop.tenant_id,
        property_id=prop.id,
        direction="outbound",
        peer=to_number,
        personality=personality,
    )
    # The answer webhook verifies every request that reaches it. TeXML isn't
    # signature-signed, so when verification falls back to a URL secret the answer
    # URL has to carry it — otherwise our own check refuses the call we just placed
    # and the callee is connected to nothing.
    params = {"token": token}
    if not s.telnyx_public_key and s.telnyx_webhook_secret:
        params["wh"] = s.telnyx_webhook_secret
    answer_url = f"{_public_https_base()}/incoming-call-telnyx?{urlencode(params)}"
    endpoint = f"{TELNYX_API_BASE}/texml/calls/{s.telnyx_connection_id}"

    async with httpx.AsyncClient(timeout=20.0) as client:
        r = await client.post(
            endpoint,
            headers={"Authorization": f"Bearer {s.telnyx_api_key}"},
            data={"To": to_number, "From": prop.phone_number, "Url": answer_url},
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
