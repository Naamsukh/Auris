from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import Response

from ...config import get_settings
from ...pipeline.voice_pipeline import CallContext, run_voice_pipeline
from ...services import call_routing, call_tokens, webhook_signatures
from ...services.telnyx_service import _build_reject_texml, _build_stream_texml

logger = logging.getLogger(__name__)
router = APIRouter(tags=["telnyx"])


@router.post("/incoming-call-telnyx")
async def incoming_call_telnyx(request: Request) -> Response:
    """TeXML webhook Telnyx hits for an inbound call, or as an outbound answer URL.

    Outbound legs arrive with a token already on the URL (minted when the call was
    placed), which is simply forwarded onto the stream. Inbound legs have no token
    yet, so this is where the dialed number decides whose call it is.
    """
    s = get_settings()
    if not s.telnyx_websocket_url:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "TELNYX_WEBSOCKET_URL not set (need a public wss:// URL for audio)",
        )

    # Read the raw body before parsing: the signature covers those exact bytes,
    # and request.form() consumes the stream.
    raw_body = await request.body()
    if not webhook_signatures.verify_telnyx(
        raw_body=raw_body,
        signature=request.headers.get("telnyx-signature-ed25519"),
        timestamp=request.headers.get("telnyx-timestamp"),
        secret_param=request.query_params.get("wh"),
    ):
        logger.warning("rejected an inbound Telnyx webhook that could not be verified")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid webhook signature")

    form = await request.form()
    ws_base = s.telnyx_websocket_url.rstrip("/") + "/ws/telnyx"

    existing_token = request.query_params.get("token")
    if existing_token:
        # Outbound: the token was minted when the call was placed, and this
        # webhook is only relaying it to the media stream.
        return Response(
            content=_build_stream_texml(f"{ws_base}?token={existing_token}"),
            media_type="application/xml",
        )

    routed = await call_routing.route_by_dialed_number(str(form.get("To") or ""))
    if routed is None:
        return Response(content=_build_reject_texml(), media_type="application/xml")

    token = call_tokens.issue(
        tenant_id=routed.tenant_id,
        property_id=routed.property_id,
        direction="inbound",
        call_sid=str(form.get("CallSid") or form.get("CallSidLegacy") or "") or None,
        peer=str(form.get("From") or "") or None,
    )
    logger.info("routed an inbound Telnyx call to property %s", routed.property_id)
    return Response(
        content=_build_stream_texml(f"{ws_base}?token={token}"), media_type="application/xml"
    )


@router.websocket("/ws/telnyx")
async def telnyx_stream(websocket: WebSocket) -> None:
    """Telnyx Media Streaming WebSocket endpoint."""
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    try:
        claims = call_tokens.verify(token)
    except call_tokens.CallTokenError as exc:
        logger.warning("rejected a Telnyx media stream: %s", exc)
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    routed = await call_routing.load_property(claims.tenant_id, claims.property_id)
    if routed is None:
        logger.warning("call token names a property that is gone or disconnected")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    try:
        await run_voice_pipeline(
            websocket,
            provider="telnyx",
            ctx=CallContext(
                tenant_id=claims.tenant_id,
                property_id=claims.property_id,
                property=routed,
                direction=claims.direction,
                expected_call_sid=claims.call_sid,
                peer=claims.peer,
                personality=claims.personality,
            ),
        )
    except WebSocketDisconnect:
        logger.info("Telnyx stream disconnected")
    except Exception:
        logger.exception("Voice pipeline crashed")
        await websocket.close()
