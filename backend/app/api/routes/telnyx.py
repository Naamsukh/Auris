from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import Response

from ...config import get_settings
from ...pipeline.voice_pipeline import run_voice_pipeline
from ...services.telnyx_service import _build_stream_texml

logger = logging.getLogger(__name__)
router = APIRouter(tags=["telnyx"])


@router.post("/incoming-call-telnyx")
async def incoming_call_telnyx(request: Request) -> Response:
    """TeXML webhook Telnyx hits when an inbound call arrives (or for outbound
    answer URL). Returns a `<Connect><Stream>` document pointing at the same
    WSS endpoint used by the pipeline.

    For outbound calls the answer URL carries a `?personality=` query param,
    which we forward onto the stream URL so the pipeline picks the right voice.
    Inbound calls have no param and fall back to the default personality.
    """
    s = get_settings()
    if not s.telnyx_websocket_url:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "TELNYX_WEBSOCKET_URL not set (need a public wss:// URL for audio)",
        )
    ws_url = s.telnyx_websocket_url.rstrip("/") + "/ws/telnyx"
    personality = request.query_params.get("personality")
    if personality:
        ws_url += f"?personality={personality}"
    return Response(content=_build_stream_texml(ws_url), media_type="application/xml")


@router.websocket("/ws/telnyx")
async def telnyx_stream(websocket: WebSocket) -> None:
    """Telnyx Media Streaming WebSocket endpoint."""
    await websocket.accept()
    personality = websocket.query_params.get("personality")
    try:
        await run_voice_pipeline(websocket, provider="telnyx", personality_key=personality)
    except WebSocketDisconnect:
        logger.info("Telnyx stream disconnected")
    except Exception:
        logger.exception("Voice pipeline crashed")
        await websocket.close()
