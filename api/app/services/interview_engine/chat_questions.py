"""Ground chat actions in the displayed question list. Never reinterpret a new search as it."""

import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import ChatMessage, ChatThread
from app.schemas.chat import ChatMessageCreateBody
from app.schemas.question_search import DiscoveryResult
from app.services.interview_engine.candidate_store import set_feedback
from app.services.interview_engine.discovery import discover_questions

_RATINGS = {"有用": "useful", "不相关": "irrelevant", "有误": "incorrect", "撤销反馈": None}


@dataclass
class QuestionReply:
    kind: str
    content: str
    metadata: dict[str, Any]
    citations: list[dict[str, Any]] = field(default_factory=list)


def render_questions(result: DiscoveryResult) -> QuestionReply:
    """Render direct quotations. No LLM rewriting or fabricated references."""
    metadata = {"web_status": result.web_status}
    if not result.items:
        text = f"没有找到适合「{result.role_title}」的练习题。{result.note}"
        return QuestionReply("search", text, metadata)

    lines = [f"「{result.role_title}」练习题"]
    citations = []
    web_indexes = []
    for index, item in enumerate(result.items, 1):
        tag = ""
        if item.source_type == "web":
            web_indexes.append(index)
            tag = " · 联网候选" if item.feedback != "useful" else " · 已标有用"
        lines.append(f"{index}. {item.question_text} [{index}]{tag}")
        citation = item.model_dump(mode="json", exclude_none=True, exclude={"question_text"})
        citation.update(index=index, quote=item.question_text, is_question=True)
        if item.document_id:
            citation.update(chunk_id=citation["source_id"], source_available=True)
            citation["source_id"] = str(item.document_id)
        citations.append(citation)
    lines.append(result.note)
    if web_indexes:
        if result.web_status != "searched":
            lines.append("联网候选题来自搜索摘要，未经核实。")
        n = web_indexes[0]
        lines.append(f"评价联网题可发 /有用 {n}、/不相关 {n}、/有误 {n} 或 /撤销反馈 {n}。")
    return QuestionReply("search", "\n\n".join(lines), metadata, citations)


async def _rate(
    db: AsyncSession,
    thread: ChatThread,
    action: str,
    index: int,
) -> QuestionReply:
    # A follow-up rating must reuse the same numbers. A new result (even an empty
    # one) or an ordinary answer ends that context. Pre-migration replies are NULL.
    citations = await db.scalar(
        select(ChatMessage.citations_json)
        .where(
            ChatMessage.thread_id == thread.id,
            ChatMessage.role == "assistant",
            ChatMessage.reply_kind.is_distinct_from("feedback"),
        )
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(1)
    )
    match = next(
        (c for c in citations or [] if c.get("is_question") and c.get("index") == index), None
    )
    if match is None:
        raise APIError(400, 40001, "当前回复里没有这道题，请先查题并核对题号")
    if match.get("source_type") != "web":
        raise APIError(400, 40001, "该题来自本地，仅联网候选题可标记反馈")
    value = _RATINGS[action]
    row = await set_feedback(
        db,
        user_id=thread.user_id,
        candidate_id=UUID(match["source_id"]),
        feedback=value,
    )
    if row is None:
        raise APIError(404, 40401, "该候选题已不可用")
    message = (
        f"已撤销第 {index} 题的反馈。" if value is None else f"第 {index} 题已标为「{action}」。"
    )
    return QuestionReply(
        "feedback",
        message,
        {"feedback": {"source_id": str(row.id), "value": value}},
    )


async def question_reply(
    db: AsyncSession,
    *,
    thread: ChatThread,
    body: ChatMessageCreateBody,
) -> QuestionReply | None:
    if body.content.startswith(tuple("/" + key for key in _RATINGS)):
        command = re.fullmatch(r"/(\S+)[ \t]+(10|[1-9])", body.content)
        if (
            not command
            or command[1] not in _RATINGS
            or body.question_search
            or body.referenced_doc_ids
        ):
            raise APIError(400, 40001, "请单独发送反馈和题号，例如 /有用 2")
        return await _rate(db, thread, command[1], int(command[2]))
    if body.question_search:
        result = await discover_questions(db, user_id=thread.user_id, body=body.question_search)
        return render_questions(result)
    return None
