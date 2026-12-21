"""Track which private excerpts a model saw, including through earlier replies."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatMessage, ChatThread
from app.services.rag.sources import SourceKey, live_sources, source_key

_HISTORY_LIMIT = 12
# Bound transitive provenance even for a very long thread. When full, omit an
# older reply from the prompt instead of dropping part of its provenance.
_MAX_SOURCES = _HISTORY_LIMIT * 5


@dataclass
class PromptHistory:
    messages: list[ChatMessage]
    sources: dict[str, str]


def _untracked(message: ChatMessage) -> bool:
    return (
        message.role == "assistant" and not message.reply_kind and message.context_sources is None
    )


async def _legacy_boundary_unknown(db: AsyncSession, rows: list[ChatMessage]) -> bool:
    """Pre-upgrade answers could quote earlier documents without any markers."""
    if len(rows) < _HISTORY_LIMIT or not any(map(_untracked, rows)):
        return False
    first = rows[0]
    older = select(ChatMessage.id).where(
        ChatMessage.thread_id == first.thread_id,
        tuple_(ChatMessage.created_at, ChatMessage.id) < (first.created_at, first.id),
        ChatMessage.role == "assistant",
        ChatMessage.citations_json.contains([{"source_type": "library_doc"}]),
    )
    return bool(await db.scalar(select(older.exists())))


def _own_sources(message: ChatMessage) -> set[SourceKey] | None:
    if message.context_sources is not None:
        try:
            return {(UUID(doc), UUID(chunk)) for chunk, doc in message.context_sources.items()}
        except (AttributeError, TypeError, ValueError):
            return None

    keys = set()
    for citation in message.citations_json:
        if citation.get("source_type") != "library_doc" and "document_id" not in citation:
            continue
        key = source_key(citation)
        if key is None:
            return None
        keys.add(key)
    return keys


def _dependencies(rows: list[ChatMessage], unknown: bool) -> dict[UUID, set[SourceKey]]:
    result = {}
    earlier: set[SourceKey] = set()
    for message in rows:
        if message.role != "assistant":
            continue
        keys = _own_sources(message)
        if keys is None:
            unknown = True
            continue
        # Old model replies could depend on everything that came before them.
        # Direct question lists never consume earlier conversation history.
        if _untracked(message):
            if unknown:
                continue
            keys.update(earlier)
        result[message.id] = keys
        earlier.update(keys)
    return result


async def prompt_history(
    db: AsyncSession,
    thread: ChatThread,
    current: ChatMessage,
    candidates: Sequence[Mapping[str, Any]],
) -> PromptHistory:
    rows = list(
        await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread.id, ChatMessage.id != current.id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(_HISTORY_LIMIT)
        )
    )
    rows.reverse()
    dependencies = _dependencies(rows, await _legacy_boundary_unknown(db, rows))
    live = await live_sources(db, thread.user_id, set().union(*dependencies.values()))
    sources = {key for item in candidates if (key := source_key(item))}
    messages = []
    for message in reversed(rows):
        if message.role == "assistant":
            keys = dependencies.get(message.id)
            if keys is None or not keys <= live or len(sources | keys) > _MAX_SOURCES:
                continue
            sources.update(keys)
        messages.append(message)
    messages.reverse()
    return PromptHistory(messages, {str(chunk): str(doc) for doc, chunk in sources})
