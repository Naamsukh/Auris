from __future__ import annotations

import logging

import httpx

from ..config import get_settings

logger = logging.getLogger(__name__)

TELNYX_API_BASE = "https://api.telnyx.com/v2"


def _build_stream_texml(ws_url: str) -> str:
    """TeXML returned to Telnyx that opens a media stream against our WSS endpoint.

    Unlike Twilio's `<Connect><Stream>` (bidirectional by default), Telnyx's
    `<Stream>` is inbound-only unless `bidirectionalMode` is set — without it,
    the bot's outbound audio is silently dropped. `bidirectionalCodec` is set
    to PCMA to match the codec Telnyx is negotiating on the PSTN leg.
    """
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Connect><Stream url="{ws_url}" bidirectionalMode="rtp" bidirectionalCodec="PCMA" /></Connect>'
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
    from urllib.parse import urlencode

    query = urlencode({k: v for k, v in {"personality": personality or "", "direction": "outbound"}.items() if v})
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
    data = body.get("data", body)
    # TeXML endpoint mirrors Twilio's REST shape (PascalCase: `Sid`, `CallSid`).
    # Call Control API uses lowercase (`call_control_id`). Cover both.
    return (
        data.get("sid")
        or data.get("Sid")
        or data.get("CallSid")
        or data.get("call_control_id")
        or ""
    )
