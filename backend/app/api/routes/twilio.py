from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import Response

from ...config import get_settings
from ...pipeline.voice_pipeline import CallContext, run_voice_pipeline
from ...services import call_routing, call_tokens, webhook_signatures
from ...services.twilio_service import _build_reject_twiml, _build_stream_twiml

logger = logging.getLogger(__name__)
router = APIRouter(tags=["twilio"])


@router.post("/incoming-call")
async def incoming_call(request: Request) -> Response:
    """TwiML webhook Twilio hits when an inbound call arrives.

    Three things happen, and the order matters: prove the request is Twilio's,
    work out which hotel was dialled, and only then mint a token granting access
    to that hotel's agent. Doing the lookup first would let anyone probe which of
    our numbers are live.
    """
    s = get_settings()
    if not s.twilio_websocket_url:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "TWILIO_WEBSOCKET_URL not set (need a public wss:// URL for audio)",
        )

    form = {key: str(value) for key, value in (await request.form()).items()}
    if not webhook_signatures.verify_twilio(
        url=webhook_signatures.public_url_for("/incoming-call"),
        form=form,
        signature=request.headers.get("X-Twilio-Signature"),
    ):
        logger.warning("rejected an inbound Twilio webhook with a bad signature")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid webhook signature")

    routed = await call_routing.route_by_dialed_number(form.get("To") or "")
    if routed is None:
        # No hotel owns this number. Hang up rather than answering as somebody.
        return Response(content=_build_reject_twiml(), media_type="application/xml")

    token = call_tokens.issue(
        tenant_id=routed.tenant_id,
        property_id=routed.property_id,
        direction="inbound",
        call_sid=form.get("CallSid"),
        peer=form.get("From"),
    )
    # The token is the only parameter. Personality, call id, and caller number
    # used to ride here as plain query params, which anyone who reached the socket
    # could set for themselves; they now come from the token and the property row.
    ws_url = f"{s.twilio_websocket_url.rstrip('/')}/ws/twilio?token={token}"
    logger.info("routed an inbound call to property %s", routed.property_id)
    return Response(content=_build_stream_twiml(ws_url), media_type="application/xml")


@router.websocket("/ws/twilio")
async def twilio_stream(websocket: WebSocket) -> None:
    """Twilio Media Streams WebSocket endpoint.

    Refused before the handshake completes when the token doesn't hold up, so an
    unauthenticated connection costs nothing: a running pipeline holds open STT,
    LLM, and TTS connections, which is the expensive thing to protect.
    """
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    try:
        claims = call_tokens.verify(token)
    except call_tokens.CallTokenError as exc:
        logger.warning("rejected a Twilio media stream: %s", exc)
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
            provider="twilio",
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
        logger.info("Twilio stream disconnected")
    except Exception:
        logger.exception("Voice pipeline crashed")
        await websocket.close()
