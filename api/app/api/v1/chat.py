from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import CurrentUser, Database
from app.core.config import get_settings
from app.core.responses import APIError, success_response
from app.models import (
    Application,
    ChatMessage,
    ChatThread,
    LibraryDocument,
)
from app.providers.embedding import EmbeddingProvider, create_embedding_provider
from app.providers.llm import LLMProvider, resolve_user_llm
from app.schemas.chat import ChatMessageCreateBody, ChatThreadCreateBody
from app.services import chat_context
from app.services.interview_engine.chat_questions import QuestionReply, question_reply
from app.services.rag.chunker import DEFAULT_CHUNK_CHARS
from app.services.rag.citations import answer_citations
from app.services.rag.retriever import embed_query, hybrid_search_chunks

router = APIRouter()


def get_chat_llm(user: CurrentUser) -> LLMProvider:
    return resolve_user_llm(user).provider


def get_chat_embedding() -> EmbeddingProvider:
    return create_embedding_provider()


def _sse(event: str, data: Mapping[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


async def _owned_thread(
    db: AsyncSession,
    *,
    thread_id: UUID,
    user_id: UUID,
) -> ChatThread:
    thread = await db.scalar(
        select(ChatThread).where(ChatThread.id == thread_id, ChatThread.user_id == user_id)
    )
    if thread is None:
        raise APIError(404, 40401, "对话不存在")
    return thread


def _citation_data(source: Mapping[str, Any], index: int) -> dict[str, str | int]:
    content = str(source.get("content", ""))
    return {
        "index": index,
        "source_type": "library_doc",
        "source_id": str(source["document_id"]),
        "document_id": str(source["document_id"]),
        "chunk_id": str(source["id"]),
        "title": str(source["doc_title"]),
        "heading_path": str(source["heading_path"] or ""),
        "quote": content[:DEFAULT_CHUNK_CHARS],
    }


async def _available_documents(
    db: AsyncSession, user_id: UUID, document_ids: set[UUID]
) -> set[UUID]:
    if not document_ids:
        return set()
    return set(
        await db.scalars(
            select(LibraryDocument.id).where(
                or_(LibraryDocument.user_id == user_id, LibraryDocument.visibility == "system"),
                LibraryDocument.id.in_(document_ids),
                LibraryDocument.parse_status.in_(["indexed", "completed"]),
            )
        )
    )


def _thread_summary(thread: ChatThread) -> dict:
    return {
        "id": str(thread.id),
        "title": thread.title,
        "context_application_id": (
            str(thread.context_application_id) if thread.context_application_id else None
        ),
        "updated_at": thread.updated_at,
    }


@router.get("/threads")
async def list_chat_threads(
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict:
    threads = list(
        (
            await db.scalars(
                select(ChatThread)
                .where(ChatThread.user_id == user.id)
                .order_by(ChatThread.updated_at.desc(), ChatThread.id)
                .limit(100)
            )
        ).all()
    )
    return success_response(
        [_thread_summary(thread) for thread in threads],
        request_id=request.state.request_id,
    )


@router.post("/threads", status_code=201)
async def create_chat_thread(
    body: ChatThreadCreateBody,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict:
    if body.context_application_id is not None:
        application = await db.scalar(
            select(Application.id).where(
                Application.id == body.context_application_id,
                Application.user_id == user.id,
            )
        )
        if application is None:
            raise APIError(404, 40401, "关联投递不存在")
    thread = ChatThread(
        user_id=user.id,
        title=(body.title or "").strip()[:255] or "新对话",
        context_application_id=body.context_application_id,
    )
    issues = await chat_context.open_memory_issues(db, user.id)
    db.add(thread)
    await db.flush()
    response = success_response(
        {"thread": _thread_summary(thread), "suggestions": chat_context.suggestions(user, issues)},
        request_id=request.state.request_id,
    )
    await db.commit()
    return response


async def _history_page(
    db: AsyncSession, thread_id: UUID, before_id: UUID | None, limit: int
) -> tuple[list[ChatMessage], str | None]:
    query = select(ChatMessage).where(ChatMessage.thread_id == thread_id)
    if before_id is not None:
        timestamp = await db.scalar(
            select(ChatMessage.created_at).where(
                ChatMessage.thread_id == thread_id, ChatMessage.id == before_id
            )
        )
        if timestamp is None:
            raise APIError(404, 40401, "对话消息不存在")
        query = query.where(tuple_(ChatMessage.created_at, ChatMessage.id) < (timestamp, before_id))
    # Read newest first, including one extra row to determine if an older page exists.
    rows = await db.scalars(
        query.order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()).limit(limit + 1)
    )
    messages = list(rows)
    has_older = len(messages) > limit
    if has_older:
        messages.pop()
    messages.reverse()
    return messages, str(messages[0].id) if has_older else None


@router.get("/threads/{thread_id}/messages")
async def get_chat_messages(
    thread_id: UUID,
    request: Request,
    user: CurrentUser,
    db: Database,
    before_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
) -> dict:
    thread = await _owned_thread(db, thread_id=thread_id, user_id=user.id)
    messages, next_before_id = await _history_page(db, thread.id, before_id, limit)
    # Older replies stored every retrieved candidate. Keep their snapshots intact.
    citations = [answer_citations(m.content, m.citations_json) for m in messages]
    # Resolve all sources in one read without editing the historical quote snapshots.
    document_ids: set[UUID] = set()
    for references in citations:
        for citation in references:
            try:
                document_ids.add(UUID(str(citation.get("document_id"))))
            except ValueError:
                continue
    available = {str(key) for key in await _available_documents(db, user.id, document_ids)}
    return success_response(
        {
            "next_before_id": next_before_id,
            "items": [
                {
                    "id": str(message.id),
                    "role": message.role,
                    "content": message.content,
                    "referenced_doc_ids": message.referenced_doc_ids,
                    "citations_json": [
                        {**citation, "source_available": citation["document_id"] in available}
                        if "document_id" in citation
                        else citation
                        for citation in references
                    ],
                    "created_at": message.created_at,
                }
                for message, references in zip(messages, citations, strict=True)
            ],
        },
        request_id=request.state.request_id,
    )


def _event_response(events: Iterable[str] | AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _question_response(
    db: AsyncSession, thread: ChatThread, reply: QuestionReply
) -> StreamingResponse:
    """Persist a deterministic question action together with its user message."""
    thread.updated_at += timedelta(microseconds=1)
    assistant = ChatMessage(
        thread_id=thread.id,
        role="assistant",
        content=reply.content,
        reply_kind=reply.kind,
        referenced_doc_ids=[],
        citations_json=reply.citations,
        created_at=thread.updated_at,
    )
    db.add(assistant)
    await db.commit()
    events = [
        _sse("delta", {"content": reply.content}),
        *(_sse("citation", citation) for citation in reply.citations),
        _sse("done", {"message_id": str(assistant.id), **reply.metadata}),
    ]
    return _event_response(iter(events))


async def _retrieve_candidates(
    db: AsyncSession,
    user_id: UUID,
    body: ChatMessageCreateBody,
    referenced_ids: list[UUID],
    embedding_provider: EmbeddingProvider,
) -> list[dict[str, str | int]]:
    sources: list[dict[str, Any]] = []
    if referenced_ids or body.auto_retrieve:
        vector = await embed_query(embedding_provider, body.content)
        sources = await hybrid_search_chunks(
            db,
            user_id=user_id,
            query_text=body.content,
            query_embedding=vector,
            document_ids=referenced_ids if referenced_ids else None,
            limit=5,
            include_public=True,
            require_positive_match=body.auto_retrieve and not referenced_ids,
        )
    return [_citation_data(source, index) for index, source in enumerate(sources, start=1)]


def _chat_model(
    request: Request, user: CurrentUser, body: ChatMessageCreateBody, llm: LLMProvider
) -> tuple[LLMProvider, str]:
    settings = get_settings()
    if get_chat_llm in request.app.dependency_overrides:
        resolved = None
    else:
        resolved = resolve_user_llm(user, settings, profile_id=body.profile_id)
        llm = resolved.provider
    if resolved is not None:
        model = resolved.model_strong if body.model == "strong" else resolved.model_fast
    else:
        model = settings.llm_model_strong if body.model == "strong" else settings.llm_model_fast

    return llm, model


async def _stream_reply(
    db: AsyncSession,
    thread: ChatThread,
    user_message: ChatMessage,
    llm: LLMProvider,
    model: str,
    messages: list[dict[str, str]],
    candidates: list[dict[str, str | int]],
) -> AsyncIterator[str]:
    parts: list[str] = []
    try:
        async for delta in llm.stream(messages, model=model):
            if not delta:
                continue
            parts.append(delta)
            yield _sse("delta", {"content": delta})

        content = "".join(parts)
        if not content.strip():
            raise ValueError("The model stream contained no answer")
        citations = answer_citations(content, candidates)
        assistant_created_at = max(
            datetime.now(UTC), user_message.created_at + timedelta(microseconds=1)
        )
        assistant = ChatMessage(
            thread_id=thread.id,
            role="assistant",
            content=content,
            referenced_doc_ids=user_message.referenced_doc_ids,
            citations_json=citations,
            created_at=assistant_created_at,
        )
        thread.updated_at = assistant_created_at
        db.add(assistant)
        await db.commit()
        for citation in citations:
            yield _sse("citation", {**citation, "source_available": True})
        yield _sse("done", {"message_id": str(assistant.id)})
    except Exception:
        await db.rollback()
        yield _sse("error", {"code": 50001, "message": "AI 搭档暂时无法回答，请稍后重试"})


@router.post("/threads/{thread_id}/messages")
async def send_chat_message(
    thread_id: UUID,
    body: ChatMessageCreateBody,
    request: Request,
    user: CurrentUser,
    db: Database,
    llm: Annotated[LLMProvider, Depends(get_chat_llm)],
    embedding_provider: Annotated[EmbeddingProvider, Depends(get_chat_embedding)],
) -> StreamingResponse:
    thread = await _owned_thread(db, thread_id=thread_id, user_id=user.id)
    referenced_ids = list(dict.fromkeys(body.referenced_doc_ids))
    if referenced_ids:
        accessible_ids = await _available_documents(db, user.id, set(referenced_ids))
        if accessible_ids != set(referenced_ids):
            raise APIError(404, 40401, "引用资料不存在或尚未索引")

    reply = await question_reply(db, thread=thread, body=body)
    # A pre-stream 503 can be retried. Do not persist the question until retrieval succeeds.
    candidates = []
    if reply is None:
        candidates = await _retrieve_candidates(
            db, user.id, body, referenced_ids, embedding_provider
        )
    # Direct replies can share a system clock tick with the request. Keep history
    # ordered by time instead of falling through to a random UUID tie-break.
    now = max(datetime.now(UTC), thread.updated_at + timedelta(microseconds=1))
    user_message = ChatMessage(
        thread_id=thread.id,
        role="user",
        content=body.content,
        referenced_doc_ids=[str(document_id) for document_id in referenced_ids],
        citations_json=[],
        created_at=now,
    )
    if thread.title == "新对话":
        thread.title = body.content[:72]
    thread.updated_at = now
    db.add(user_message)
    if reply is not None:
        return await _question_response(db, thread, reply)

    await db.flush()
    context = await chat_context.memory_context(db, user=user, thread=thread)
    history = list(
        (
            await db.scalars(
                select(ChatMessage)
                .where(ChatMessage.thread_id == thread.id, ChatMessage.id != user_message.id)
                .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
                .limit(12)
            )
        ).all()
    )
    history.reverse()
    messages = chat_context.prompt_messages(
        context=context,
        history=history,
        user_content=body.content,
        candidates=candidates,
    )
    llm, model = _chat_model(request, user, body, llm)
    # Once streaming begins, keep the user's input even if the model is interrupted.
    await db.commit()
    return _event_response(
        _stream_reply(db, thread, user_message, llm, model, messages, candidates)
    )
