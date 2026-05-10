from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ...agents.router_agent import ChatSession

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])


@router.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket) -> None:
    """Text-only chat with the agent. Bypasses STT/TTS for testing logic."""
    await websocket.accept()
    session = ChatSession()
    try:
        while True:
            user_text = await websocket.receive_text()
            try:
                reply = await session.handle(user_text)
            except Exception:  # noqa: BLE001
                logger.exception("chat handler error")
                reply = "Sorry, something went wrong on my end. Could you try again?"
            await websocket.send_text(reply)
    except WebSocketDisconnect:
        logger.debug("chat websocket disconnected")
