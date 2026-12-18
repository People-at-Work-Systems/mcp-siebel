"""Conversation and chat endpoints. A turn streams as Server-Sent Events
(``text/event-stream``) in the body of the POST that starts it; the UI reads
it with ``fetch``. Event types: ``turn``, ``text``, ``tool_call``,
``confirmation_required``, ``tool_result``, ``done``, ``error``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from ..auth import SessionContext, current_session
from ..chat import ChatService, TurnInProgressError
from ..store import ConversationRecord, StoredMessage

router = APIRouter(prefix="/conversations")


def _chat(request: Request) -> ChatService:
    chat: ChatService | None = request.app.state.chat
    if chat is None:
        raise HTTPException(status_code=503, detail="chat_not_configured")
    return chat


def _owned(chat: ChatService, session: SessionContext, conversation_id: str) -> ConversationRecord:
    record = chat.conversations.get(session.sub, conversation_id)
    if record is None:
        raise HTTPException(status_code=404, detail="conversation_not_found")
    return record


def _summary(record: ConversationRecord) -> dict[str, Any]:
    return {"id": record.id, "title": record.title, "created_at": record.created_at, "updated_at": record.updated_at}


def _message(item: StoredMessage) -> dict[str, Any]:
    m = item.message
    return {
        "role": m.role,
        "content": m.content,
        "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in m.tool_calls],
        "tool_call_id": m.tool_call_id,
        "tool_name": m.tool_name,
        "is_error": m.is_error,
        "meta": item.meta,
        "created_at": item.created_at,
    }


class NewConversation(BaseModel):
    title: str = Field(default="", max_length=200)


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class UserMessage(BaseModel):
    content: str = Field(min_length=1)


class Confirmation(BaseModel):
    approve: bool


@router.get("")
async def list_conversations(
    request: Request, session: SessionContext = Depends(current_session)
) -> list[dict[str, Any]]:
    return [_summary(r) for r in _chat(request).conversations.list_for(session.sub)]


@router.post("", status_code=201)
async def create_conversation(
    body: NewConversation, request: Request, session: SessionContext = Depends(current_session)
) -> dict[str, Any]:
    return _summary(_chat(request).conversations.create(session.sub, body.title.strip()))


@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: str, request: Request, session: SessionContext = Depends(current_session)
) -> dict[str, Any]:
    chat = _chat(request)
    record = _owned(chat, session, conversation_id)
    return {**_summary(record), "messages": [_message(m) for m in chat.conversations.messages(session.sub, record.id)]}


@router.patch("/{conversation_id}")
async def rename_conversation(
    conversation_id: str, body: Rename, request: Request, session: SessionContext = Depends(current_session)
) -> dict[str, Any]:
    chat = _chat(request)
    _owned(chat, session, conversation_id)
    chat.conversations.rename(session.sub, conversation_id, body.title.strip())
    return _summary(_owned(chat, session, conversation_id))


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str, request: Request, session: SessionContext = Depends(current_session)
) -> Response:
    chat = _chat(request)
    _owned(chat, session, conversation_id)
    chat.conversations.delete(session.sub, conversation_id)
    return Response(status_code=204)


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: str, body: UserMessage, request: Request, session: SessionContext = Depends(current_session)
) -> StreamingResponse:
    chat = _chat(request)
    record = _owned(chat, session, conversation_id)
    limit = request.app.state.settings.guardrails.limits.max_message_chars
    if len(body.content) > limit:
        raise HTTPException(status_code=413, detail="message_too_long")
    try:
        stream = await chat.stream_turn(session, record, body.content)
    except TurnInProgressError as exc:
        raise HTTPException(status_code=409, detail="turn_in_progress") from exc
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        # No caching, and tell proxies not to buffer the stream.
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/{conversation_id}/confirmations/{call_id}", status_code=204)
async def answer_confirmation(
    conversation_id: str,
    call_id: str,
    body: Confirmation,
    request: Request,
    session: SessionContext = Depends(current_session),
) -> Response:
    chat = _chat(request)
    _owned(chat, session, conversation_id)
    if not chat.resolve_confirmation(session.sub, conversation_id, call_id, body.approve):
        raise HTTPException(status_code=404, detail="no_pending_confirmation")
    return Response(status_code=204)
