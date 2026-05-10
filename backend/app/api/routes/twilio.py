from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ...pipeline.voice_pipeline import run_voice_pipeline

logger = logging.getLogger(__name__)
router = APIRouter(tags=["twilio"])


@router.websocket("/ws/twilio")
async def twilio_stream(websocket: WebSocket) -> None:
    """Twilio Media Streams WebSocket endpoint.

    Receives μ-law audio from Twilio (started by inline TwiML in
    `services.twilio_service.place_outbound_call`) and runs the Pipecat
    pipeline for the duration of the call.
    """
    await websocket.accept()
    try:
        await run_voice_pipeline(websocket)
    except WebSocketDisconnect:
        logger.info("Twilio stream disconnected")
    except Exception:
        logger.exception("Voice pipeline crashed")
        await websocket.close()
