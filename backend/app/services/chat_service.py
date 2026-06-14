"""Chat session service: persistence + per-turn LLM loop.

Mirrors the voice pipeline's behavior over HTTP — Moss retrieval (with
booking-slot skip), context trim to last N turns, single Groq call with the
`submit_booking` tool, follow-up call to summarize tool results.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.booking_agent import SUBMIT_TOOL, persist_booking
from ..agents.groq_client import get_groq
from ..agents.prompts import CHAT_SYSTEM
from ..config import get_settings
from ..models import ChatMessage, ChatSession
from .moss_service import get_moss_service

logger = logging.getLogger(__name__)


# How many recent (user/assistant/tool) messages we send to the LLM. Mirrors
# voice_pipeline.ContextTrimmer's `keep_recent=10`.
HISTORY_KEEP_RECENT = 10

# Phrases that mark the bot's most recent assistant turn as a booking slot
# question. When the bot last asked "what's your name?" etc., the user's next
# message is a slot value, not an FAQ question — skipping Moss saves a round
# trip. Same list as voice_pipeline._BOOKING_SLOT_PHRASES.
_BOOKING_SLOT_PHRASES = (
    "full name",
    "your name",
    "what date",
    "what time",
    "when would",
    "reason for",
    "what's the meeting",
    "meeting about",
)


@dataclass
class TurnResult:
    user_message: ChatMessage
    assistant_message: ChatMessage


class SessionClosedError(Exception):
    pass


class SessionNotFoundError(Exception):
    pass


# ---- session CRUD -----------------------------------------------------------


async def create_session(db: AsyncSession) -> ChatSession:
    session = ChatSession()
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def list_sessions(db: AsyncSession, limit: int = 50) -> list[tuple[ChatSession, int]]:
    """Return (session, message_count) pairs, newest first."""
    stmt = (
        select(ChatSession, func.count(ChatMessage.id))
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [(s, int(c or 0)) for s, c in rows]


async def get_session(db: AsyncSession, session_id: int) -> ChatSession:
    session = await db.get(ChatSession, session_id)
    if session is None:
        raise SessionNotFoundError(f"session {session_id} not found")
    return session


async def get_messages(db: AsyncSession, session_id: int) -> list[ChatMessage]:
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.asc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def close_session(db: AsyncSession, session_id: int) -> ChatSession:
    session = await get_session(db, session_id)
    if session.closed_at is None:
        session.closed_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(session)
    return session


# ---- per-turn handler -------------------------------------------------------


def _last_assistant_was_booking_slot(messages: list[ChatMessage]) -> bool:
    for msg in reversed(messages):
        if msg.role != "assistant":
            continue
        text = (msg.content or "").lower()
        if "?" not in text:
            return False
        return any(p in text for p in _BOOKING_SLOT_PHRASES)
    return False


def _build_system_prompt() -> str:
    today = datetime.now(UTC).strftime("%A, %B %d, %Y")
    return CHAT_SYSTEM.format(today=today)


def _trim_history(messages: list[ChatMessage]) -> list[dict]:
    """Convert recent ChatMessage rows to OpenAI-format dicts.

    Keeps only the last HISTORY_KEEP_RECENT turns. Each assistant row that had
    tool_calls is emitted as an assistant message + matching tool message so
    the LLM sees a valid tool-use sequence.
    """
    recent = messages[-HISTORY_KEEP_RECENT:]
    out: list[dict] = []
    for m in recent:
        if m.role == "user":
            out.append({"role": "user", "content": m.content})
        elif m.role == "assistant":
            entry: dict = {"role": "assistant", "content": m.content or ""}
            if m.tool_call_json:
                try:
                    tc = json.loads(m.tool_call_json)
                    entry["tool_calls"] = tc.get("tool_calls", [])
                except json.JSONDecodeError:
                    pass
            out.append(entry)
            if m.tool_result_json:
                try:
                    tr = json.loads(m.tool_result_json)
                    out.append(
                        {
                            "role": "tool",
                            "tool_call_id": tr.get("tool_call_id", ""),
                            "content": json.dumps(tr.get("result", {})),
                        }
                    )
                except json.JSONDecodeError:
                    pass
    return out


async def _execute_submit_booking(args: dict) -> dict:
    requested_dt = datetime.fromisoformat(args["datetime_iso"])
    if requested_dt.tzinfo is None:
        requested_dt = requested_dt.replace(tzinfo=UTC)
    booking_id = await persist_booking(
        args["name"],
        requested_dt,
        args["reason"],
    )
    return {
        "ok": True,
        "booking_id": booking_id,
        "confirmation": (
            f"Booked. Confirmation #{booking_id} for {args['name']} on "
            f"{requested_dt.strftime('%A, %B %d at %-I:%M %p UTC')}."
        ),
    }


async def post_user_message(
    db: AsyncSession, session_id: int, user_text: str
) -> TurnResult:
    s = get_settings()
    # reasoning_effort only applies to gpt-oss / reasoning models; "low" keeps
    # latency and reasoning-token cost down while preserving reliable tool calls.
    reasoning_kwargs = (
        {"reasoning_effort": s.groq_reasoning_effort} if "gpt-oss" in s.groq_model else {}
    )
    session = await get_session(db, session_id)
    if session.closed_at is not None:
        raise SessionClosedError(f"session {session_id} is closed")

    user_text = user_text.strip()
    existing = await get_messages(db, session_id)

    user_msg = ChatMessage(session_id=session_id, role="user", content=user_text)
    db.add(user_msg)
    if not existing and not session.title:
        session.title = user_text[:120]
    await db.commit()
    await db.refresh(user_msg)

    history_with_user = existing + [user_msg]

    msgs: list[dict] = [{"role": "system", "content": _build_system_prompt()}]

    # Moss retrieval (skip on booking-slot turns).
    moss_used = False
    if _last_assistant_was_booking_slot(existing):
        logger.info("Moss skipped (booking slot turn) | query=%r", user_text)
    else:
        try:
            snippets = await get_moss_service().query(user_text, top_k=5)
        except Exception as e:  # noqa: BLE001
            logger.warning("Moss query failed: %s", e)
            snippets = []
        if snippets:
            ctx = "Retrieved context:\n" + "\n---\n".join(snippets)
            msgs.append({"role": "system", "content": ctx})
            moss_used = True
        logger.info(
            "Moss retrieval | query=%r | hits=%d | used=%s",
            user_text,
            len(snippets),
            moss_used,
        )

    msgs.extend(_trim_history(history_with_user))

    client = get_groq()
    t0 = time.perf_counter()

    resp = await client.chat.completions.create(
        model=s.groq_model,
        messages=msgs,  # type: ignore[arg-type]
        tools=[SUBMIT_TOOL],  # type: ignore[arg-type]
        tool_choice="auto",
        temperature=0.3,
        **reasoning_kwargs,
    )
    msg = resp.choices[0].message

    tool_call_json: str | None = None
    tool_result_json: str | None = None
    reply_text: str

    if msg.tool_calls:
        call = msg.tool_calls[0]
        tool_call_json = json.dumps(
            {
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                ]
            }
        )

        result: dict
        try:
            if call.function.name != "submit_booking":
                result = {"error": f"unknown tool {call.function.name}"}
            else:
                args = json.loads(call.function.arguments)
                result = await _execute_submit_booking(args)
        except (KeyError, ValueError, json.JSONDecodeError) as e:
            logger.warning("submit_booking failed: %s", e)
            result = {"error": "failed to parse booking arguments"}

        tool_result_json = json.dumps({"tool_call_id": call.id, "result": result})

        # Follow-up call so the model produces a natural-language reply that
        # incorporates the tool result.
        follow_msgs = msgs + [
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result),
            },
        ]
        follow = await client.chat.completions.create(
            model=s.groq_model,
            messages=follow_msgs,  # type: ignore[arg-type]
            temperature=0.3,
            **reasoning_kwargs,
        )
        reply_text = follow.choices[0].message.content or result.get(
            "confirmation", "Done."
        )
    else:
        reply_text = msg.content or ""

    latency_ms = int((time.perf_counter() - t0) * 1000)

    assistant_msg = ChatMessage(
        session_id=session_id,
        role="assistant",
        content=reply_text,
        tool_call_json=tool_call_json,
        tool_result_json=tool_result_json,
        latency_ms=latency_ms,
    )
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(assistant_msg)

    return TurnResult(user_message=user_msg, assistant_message=assistant_msg)
