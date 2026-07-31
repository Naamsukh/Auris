"""Chat session service: persistence + per-turn LLM loop.

Mirrors the voice pipeline's behavior over HTTP — FAQ retrieval (with
booking-slot skip), context trim to last N turns, single Groq call with the
`submit_booking` tool, follow-up call to summarize tool results.

`post_user_message` is the original blocking, single-JSON-response turn
handler. `stream_turn` is the SSE variant used by the admin panel's chat UI:
it shares the same prep/persistence helpers but streams assistant tokens as
they arrive from the LLM instead of waiting for the full reply.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.booking_agent import SUBMIT_TOOL, persist_booking
from ..agents.llm_client import create_chat_completion
from ..agents.prompts import CHAT_SYSTEM
from ..models import ChatMessage, ChatSession
from ..models.tenant import Property
from .faq_retrieval import get_faq_retrieval_service

logger = logging.getLogger(__name__)


# How many recent (user/assistant/tool) messages we send to the LLM. Mirrors
# voice_pipeline.ContextTrimmer's `keep_recent=10`.
HISTORY_KEEP_RECENT = 10

# Phrases that mark the bot's most recent assistant turn as a booking slot
# question. When the bot last asked "what's your name?" etc., the user's next
# message is a slot value, not an FAQ question — skipping retrieval saves a round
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


async def create_session(db: AsyncSession, prop: Property) -> ChatSession:
    session = ChatSession(tenant_id=prop.tenant_id, property_id=prop.id)
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def list_sessions(
    db: AsyncSession, prop: Property, limit: int = 50
) -> list[tuple[ChatSession, int]]:
    """Return (session, message_count) pairs for this hotel, newest first."""
    stmt = (
        select(ChatSession, func.count(ChatMessage.id))
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .where(ChatSession.tenant_id == prop.tenant_id, ChatSession.property_id == prop.id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [(s, int(c or 0)) for s, c in rows]


async def get_session(db: AsyncSession, session_id: int, prop: Property) -> ChatSession:
    """Load a chat session owned by this hotel.

    A filtered select rather than `db.get`: a primary-key lookup ignores scoping,
    so another tenant's conversation would come back as if it were ours.
    """
    session = (
        await db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.tenant_id == prop.tenant_id,
                ChatSession.property_id == prop.id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        raise SessionNotFoundError(f"session {session_id} not found")
    return session


async def get_messages(db: AsyncSession, session_id: int, prop: Property) -> list[ChatMessage]:
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id, ChatMessage.tenant_id == prop.tenant_id)
        .order_by(ChatMessage.id.asc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def close_session(db: AsyncSession, session_id: int, prop: Property) -> ChatSession:
    session = await get_session(db, session_id, prop)
    if session.closed_at is None:
        session.closed_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(session)
    return session


# ---- shared turn prep / persistence -----------------------------------------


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


async def _execute_submit_booking(args: dict, prop: Property) -> dict:
    requested_dt = datetime.fromisoformat(args["datetime_iso"])
    if requested_dt.tzinfo is None:
        requested_dt = requested_dt.replace(tzinfo=UTC)
    booking_id = await persist_booking(
        args["name"],
        requested_dt,
        args["reason"],
        tenant_id=prop.tenant_id,
        property_id=prop.id,
    )
    return {
        "ok": True,
        "booking_id": booking_id,
        "confirmation": (
            f"Booked. Confirmation #{booking_id} for {args['name']} on "
            f"{requested_dt.strftime('%A, %B %d at %-I:%M %p UTC')}."
        ),
    }


async def _prepare_turn(
    db: AsyncSession, session_id: int, user_text: str, prop: Property
) -> tuple[ChatMessage, list[dict]]:
    """Persist the user's message and build the full LLM message list
    (system prompt + optional FAQ retrieval + trimmed history). Shared by the
    blocking and streaming turn handlers so their prompts never drift apart."""
    session = await get_session(db, session_id, prop)
    if session.closed_at is not None:
        raise SessionClosedError(f"session {session_id} is closed")

    user_text = user_text.strip()
    existing = await get_messages(db, session_id, prop)

    user_msg = ChatMessage(
        tenant_id=prop.tenant_id, session_id=session_id, role="user", content=user_text
    )
    db.add(user_msg)
    if not existing and not session.title:
        session.title = user_text[:120]
    await db.commit()
    await db.refresh(user_msg)

    history_with_user = existing + [user_msg]

    msgs: list[dict] = [{"role": "system", "content": _build_system_prompt()}]

    retrieval_used = False
    if _last_assistant_was_booking_slot(existing):
        logger.info("FAQ retrieval skipped (booking slot turn) | query=%r", user_text)
    else:
        try:
            snippets = await get_faq_retrieval_service().query(
                user_text, tenant_id=prop.tenant_id, property_id=prop.id, top_k=5
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("FAQ retrieval query failed: %s", e)
            snippets = []
        if snippets:
            ctx = "Retrieved context:\n" + "\n---\n".join(snippets)
            msgs.append({"role": "system", "content": ctx})
            retrieval_used = True
        logger.info(
            "FAQ retrieval | query=%r | hits=%d | used=%s",
            user_text,
            len(snippets),
            retrieval_used,
        )

    msgs.extend(_trim_history(history_with_user))
    return user_msg, msgs


async def _persist_assistant_message(
    db: AsyncSession,
    session_id: int,
    tenant_id: uuid.UUID,
    reply_text: str,
    tool_call_json: str | None,
    tool_result_json: str | None,
    latency_ms: int,
) -> ChatMessage:
    assistant_msg = ChatMessage(
        tenant_id=tenant_id,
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
    return assistant_msg


# ---- blocking turn handler (original /messages endpoint) -------------------


async def post_user_message(
    db: AsyncSession, session_id: int, user_text: str, prop: Property
) -> TurnResult:
    user_msg, msgs = await _prepare_turn(db, session_id, user_text, prop)

    t0 = time.perf_counter()

    resp = await create_chat_completion(
        messages=msgs,  # type: ignore[arg-type]
        tools=[SUBMIT_TOOL],  # type: ignore[arg-type]
        tool_choice="auto",
        temperature=0.3,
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
                result = await _execute_submit_booking(args, prop)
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
        follow = await create_chat_completion(
            messages=follow_msgs,  # type: ignore[arg-type]
            temperature=0.3,
        )
        reply_text = follow.choices[0].message.content or result.get("confirmation", "Done.")
    else:
        reply_text = msg.content or ""

    latency_ms = int((time.perf_counter() - t0) * 1000)

    assistant_msg = await _persist_assistant_message(
        db, session_id, prop.tenant_id, reply_text, tool_call_json, tool_result_json, latency_ms
    )
    return TurnResult(user_message=user_msg, assistant_message=assistant_msg)


# ---- streaming turn handler (SSE /messages/stream endpoint) -----------------


async def _stream_text_deltas(**kwargs: Any) -> AsyncIterator[str]:
    """Stream a tools-free completion, yielding each content delta as it
    arrives. Used for both the no-tool-call reply and the post-tool
    follow-up reply, since neither ever carries a tool_call."""
    stream = await create_chat_completion(**kwargs, stream=True)
    async for chunk in stream:
        delta = chunk.choices[0].delta
        if delta.content:
            yield delta.content


async def stream_turn(
    db: AsyncSession, session_id: int, user_text: str, prop: Property
) -> AsyncIterator[dict]:
    """Async generator of SSE-ready events for one chat turn:

    - {"event": "user_message", "data": {...}}   the persisted user row
    - {"event": "token", "data": {"text": "..."}} one assistant content delta
    - {"event": "done", "data": {...}}            the persisted assistant row
    - {"event": "error", "data": {"message": "..."}}

    Mirrors post_user_message's two-call (decide → optionally execute tool →
    reply) shape, but streams tokens for whichever call actually produces the
    user-facing text.
    """
    user_msg, msgs = await _prepare_turn(db, session_id, user_text, prop)
    yield {
        "event": "user_message",
        "data": {
            "id": user_msg.id,
            "session_id": user_msg.session_id,
            "role": user_msg.role,
            "content": user_msg.content,
            "created_at": user_msg.created_at.isoformat(),
        },
    }

    t0 = time.perf_counter()
    tool_call_json: str | None = None
    tool_result_json: str | None = None
    reply_text = ""

    try:
        # First call decides tool-vs-text. Streamed so plain-text replies
        # (the common case) render token-by-token with no extra round trip;
        # tool-call deltas are buffered (there's no user-facing text yet).
        stream = await create_chat_completion(
            messages=msgs,  # type: ignore[arg-type]
            tools=[SUBMIT_TOOL],  # type: ignore[arg-type]
            tool_choice="auto",
            temperature=0.3,
            stream=True,
        )
        tool_calls_acc: dict[int, dict] = {}
        first_content_seen = False
        async for chunk in stream:
            delta = chunk.choices[0].delta
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    slot = tool_calls_acc.setdefault(
                        tc.index, {"id": None, "name": None, "arguments": ""}
                    )
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function and tc.function.name:
                        slot["name"] = tc.function.name
                    if tc.function and tc.function.arguments:
                        slot["arguments"] += tc.function.arguments
            elif delta.content:
                first_content_seen = True
                reply_text += delta.content
                yield {"event": "token", "data": {"text": delta.content}}

        if tool_calls_acc and not first_content_seen:
            call = tool_calls_acc[min(tool_calls_acc)]
            tool_call_json = json.dumps(
                {
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {"name": call["name"], "arguments": call["arguments"]},
                        }
                    ]
                }
            )

            result: dict
            try:
                if call["name"] != "submit_booking":
                    result = {"error": f"unknown tool {call['name']}"}
                else:
                    args = json.loads(call["arguments"])
                    result = await _execute_submit_booking(args, prop)
            except (KeyError, ValueError, json.JSONDecodeError) as e:
                logger.warning("submit_booking failed: %s", e)
                result = {"error": "failed to parse booking arguments"}

            tool_result_json = json.dumps({"tool_call_id": call["id"], "result": result})

            follow_msgs = msgs + [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {"name": call["name"], "arguments": call["arguments"]},
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)},
            ]
            async for delta_text in _stream_text_deltas(messages=follow_msgs, temperature=0.3):
                reply_text += delta_text
                yield {"event": "token", "data": {"text": delta_text}}

            if not reply_text.strip():
                reply_text = result.get("confirmation", "Done.")
                yield {"event": "token", "data": {"text": reply_text}}
    except Exception as e:  # noqa: BLE001
        logger.exception("stream_turn failed")
        yield {"event": "error", "data": {"message": str(e)}}
        return

    latency_ms = int((time.perf_counter() - t0) * 1000)
    assistant_msg = await _persist_assistant_message(
        db, session_id, prop.tenant_id, reply_text, tool_call_json, tool_result_json, latency_ms
    )
    yield {
        "event": "done",
        "data": {
            "id": assistant_msg.id,
            "session_id": assistant_msg.session_id,
            "role": assistant_msg.role,
            "content": assistant_msg.content,
            "tool_call": json.loads(tool_call_json) if tool_call_json else None,
            "tool_result": json.loads(tool_result_json) if tool_result_json else None,
            "latency_ms": assistant_msg.latency_ms,
            "created_at": assistant_msg.created_at.isoformat(),
        },
    }
