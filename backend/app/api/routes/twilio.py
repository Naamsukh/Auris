from __future__ import annotations

import logging

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from twilio.request_validator import RequestValidator

from ...config import get_settings
from ...pipeline.voice_pipeline import run_voice_pipeline

logger = logging.getLogger(__name__)
router = APIRouter(tags=["twilio"])


@router.post(
    "/twilio/inbound",
    summary="Twilio voice webhook",
    description="Returns TwiML that hands the call's audio stream to our Pipecat WebSocket.",
)
async def twilio_inbound(request: Request) -> Response:
    settings = get_settings()

    if settings.app_env != "local":
        validator = RequestValidator(settings.twilio_auth_token)
        form = await request.form()
        signature = request.headers.get("X-Twilio-Signature", "")
        url = str(request.url)
        if not validator.validate(url, dict(form), signature):
            logger.warning("Twilio signature validation failed for %s", url)
            return Response(status_code=403, content="invalid twilio signature")

    ws_url = settings.twilio_websocket_url.rstrip("/") + "/ws/twilio"
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Connect><Stream url="{ws_url}" /></Connect>'
        "</Response>"
    )
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/ws/twilio")
async def twilio_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        await run_voice_pipeline(websocket)
    except WebSocketDisconnect:
        logger.info("Twilio stream disconnected")
    except Exception:
        logger.exception("Voice pipeline crashed")
        await websocket.close()
