from __future__ import annotations

import logging
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import Response

from ...config import get_settings
from ...pipeline.voice_pipeline import run_voice_pipeline
from ...services.twilio_service import _build_stream_twiml

logger = logging.getLogger(__name__)
router = APIRouter(tags=["twilio"])


@router.post("/incoming-call")
async def incoming_call(request: Request) -> Response:
    """TwiML webhook Twilio hits when an inbound call arrives.

    Returns a `<Connect><Stream>` document pointing at the same WSS endpoint
    used for outbound calls, so the existing pipeline handles both directions.
    The webhook form carries the call identifiers (CallSid, From), which the
    media-stream `start` event doesn't reliably include, so we forward them onto
    the WSS URL as query params for the pipeline to read.
    """
    s = get_settings()
    if not s.twilio_websocket_url:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "TWILIO_WEBSOCKET_URL not set (need a public wss:// URL for audio)",
        )
    form = await request.form()
    params = {
        "direction": "inbound",
        "cid": form.get("CallSid") or "",
        "peer": form.get("From") or "",
    }
    query = urlencode({k: v for k, v in params.items() if v})
    ws_url = s.twilio_websocket_url.rstrip("/") + "/ws/twilio?" + query
    return Response(content=_build_stream_twiml(ws_url), media_type="application/xml")


@router.websocket("/ws/twilio")
async def twilio_stream(websocket: WebSocket) -> None:
    """Twilio Media Streams WebSocket endpoint.

    Receives μ-law audio from Twilio (started by inline TwiML in
    `services.twilio_service.place_outbound_call`) and runs the Pipecat
    pipeline for the duration of the call.
    """
    await websocket.accept()
    personality = websocket.query_params.get("personality")
    try:
        await run_voice_pipeline(websocket, provider="twilio", personality_key=personality)
    except WebSocketDisconnect:
        logger.info("Twilio stream disconnected")
    except Exception:
        logger.exception("Voice pipeline crashed")
        await websocket.close()
