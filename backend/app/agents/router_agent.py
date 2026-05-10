"""LLM-based intent router. Used only on the WebSocket-chat path.

The voice (Pipecat) path uses a single GroqLLMService with all tools available
and lets the model self-route via tool selection — no separate router call.
"""

from __future__ import annotations

import json
import logging
from typing import Literal

from ..config import get_settings
from . import booking_agent, faq_agent
from .groq_client import get_groq
from .prompts import ROUTER_SYSTEM

logger = logging.getLogger(__name__)

Intent = Literal["faq", "booking"]


async def classify(history: list[dict]) -> Intent:
    s = get_settings()
    client = get_groq()
    msgs = [{"role": "system", "content": ROUTER_SYSTEM}, *history[-6:]]
    resp = await client.chat.completions.create(
        model=s.groq_model,
        messages=msgs,  # type: ignore[arg-type]
        response_format={"type": "json_object"},
        temperature=0,
    )
    content = resp.choices[0].message.content or "{}"
    try:
        data = json.loads(content)
        intent = data.get("intent", "faq")
        return "booking" if intent == "booking" else "faq"
    except json.JSONDecodeError:
        logger.warning("router returned non-JSON: %s", content)
        return "faq"


class ChatSession:
    """Per-WebSocket-connection state."""

    def __init__(self) -> None:
        self.history: list[dict] = []
        self.booking_state = booking_agent.new_state()

    async def handle(self, user_text: str) -> str:
        self.history.append({"role": "user", "content": user_text})

        if self.booking_state.active and not self.booking_state.completed:
            intent: Intent = "booking"
        else:
            intent = await classify(self.history)

        if intent == "booking":
            reply = await booking_agent.handle(user_text, self.booking_state, self.history)
        else:
            reply = await faq_agent.handle(user_text)

        self.history.append({"role": "assistant", "content": reply})
        return reply
