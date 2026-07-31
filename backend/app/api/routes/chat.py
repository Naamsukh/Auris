from __future__ import annotations

import json
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ...security import CurrentProperty, TenantDb, require_session
from ...services import chat_service

logger = logging.getLogger(__name__)
# Chat exercises the same agent as a phone call, over one hotel's own FAQs and
# writing that hotel's bookings. It used to be reachable with no credential at
# all; the whole router now requires a session.
router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(require_session)])


# ---- response shapes --------------------------------------------------------


class SessionOut(BaseModel):
    id: int
    title: str | None
    created_at: datetime
    closed_at: datetime | None


class SessionListItem(SessionOut):
    message_count: int


class MessageOut(BaseModel):
    id: int
    session_id: int
    role: str
    content: str
    tool_call: dict | None = None
    tool_result: dict | None = None
    latency_ms: int | None = None
    created_at: datetime

    @classmethod
    def from_model(cls, m) -> MessageOut:
        return cls(
            id=m.id,
            session_id=m.session_id,
            role=m.role,
            content=m.content,
            tool_call=json.loads(m.tool_call_json) if m.tool_call_json else None,
            tool_result=json.loads(m.tool_result_json) if m.tool_result_json else None,
            latency_ms=m.latency_ms,
            created_at=m.created_at,
        )


class SessionDetail(BaseModel):
    session: SessionOut
    messages: list[MessageOut]


class PostMessageBody(BaseModel):
    content: str = Field(min_length=1)


class TurnResponse(BaseModel):
    user_message: MessageOut
    assistant_message: MessageOut


# ---- routes -----------------------------------------------------------------


@router.post("/sessions", response_model=SessionOut, summary="Start a new chat session")
async def create_session(db: TenantDb, prop: CurrentProperty) -> SessionOut:
    session = await chat_service.create_session(db, prop)
    return SessionOut.model_validate(session, from_attributes=True)


@router.get(
    "/sessions",
    response_model=list[SessionListItem],
    summary="List recent chat sessions",
)
async def list_sessions(
    db: TenantDb, prop: CurrentProperty, limit: int = 50
) -> list[SessionListItem]:
    rows = await chat_service.list_sessions(db, prop, limit=limit)
    return [
        SessionListItem(
            id=s.id,
            title=s.title,
            created_at=s.created_at,
            closed_at=s.closed_at,
            message_count=count,
        )
        for s, count in rows
    ]


@router.get(
    "/sessions/{session_id}",
    response_model=SessionDetail,
    summary="Get a chat session with all its messages",
)
async def get_session(session_id: int, db: TenantDb, prop: CurrentProperty) -> SessionDetail:
    try:
        session = await chat_service.get_session(db, session_id, prop)
    except chat_service.SessionNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    messages = await chat_service.get_messages(db, session_id, prop)
    return SessionDetail(
        session=SessionOut.model_validate(session, from_attributes=True),
        messages=[MessageOut.from_model(m) for m in messages],
    )


@router.post(
    "/sessions/{session_id}/messages",
    response_model=TurnResponse,
    summary="Post a user message and get the assistant reply",
)
async def post_message(
    session_id: int,
    body: PostMessageBody,
    db: TenantDb,
    prop: CurrentProperty,
) -> TurnResponse:
    try:
        result = await chat_service.post_user_message(db, session_id, body.content, prop)
    except chat_service.SessionNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except chat_service.SessionClosedError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception("chat handler error")
        raise HTTPException(status_code=500, detail="chat handler error") from e
    return TurnResponse(
        user_message=MessageOut.from_model(result.user_message),
        assistant_message=MessageOut.from_model(result.assistant_message),
    )


@router.post(
    "/sessions/{session_id}/messages/stream",
    summary="Post a user message and stream the assistant reply as Server-Sent Events",
    description=(
        "SSE stream of events: 'user_message' (the persisted user row), 'token' "
        "(one assistant content delta, in order), 'done' (the persisted assistant "
        "row, same shape as TurnResponse.assistant_message), or 'error'."
    ),
)
async def post_message_stream(
    session_id: int,
    body: PostMessageBody,
    db: TenantDb,
    prop: CurrentProperty,
) -> StreamingResponse:
    async def event_source():
        try:
            async for event in chat_service.stream_turn(db, session_id, body.content, prop):
                yield f"event: {event['event']}\ndata: {json.dumps(event['data'])}\n\n"
        except (chat_service.SessionNotFoundError, chat_service.SessionClosedError) as e:
            yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"
        except Exception:
            logger.exception("chat stream handler error")
            yield f"event: error\ndata: {json.dumps({'message': 'chat handler error'})}\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # Disables response buffering on nginx-fronted deployments so
            # tokens flush to the client as they're generated.
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/sessions/{session_id}/close",
    response_model=SessionOut,
    summary="End a chat session",
)
async def close_session(session_id: int, db: TenantDb, prop: CurrentProperty) -> SessionOut:
    try:
        session = await chat_service.close_session(db, session_id, prop)
    except chat_service.SessionNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return SessionOut.model_validate(session, from_attributes=True)
