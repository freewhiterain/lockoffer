"""Ground chat actions in the displayed question list. Never reinterpret a new search as it."""

import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import ChatMessage, ChatThread
from app.providers.question_search import role_keyword
from app.schemas.chat import ChatMessageCreateBody
from app.schemas.question_search import DiscoveryResult, QuestionDiscovery
from app.services.interview_engine.candidate_store import (
    DisplayedVote,
    draw_useful,
    set_contribution,
    set_feedback,
)
from app.services.interview_engine.discovery import discover_questions

_RATINGS = {"有用": "useful", "不相关": "irrelevant", "有误": "incorrect", "撤销反馈": None}
_SHARING = {"贡献": True, "撤回贡献": False}
_ACTIONS = {**_RATINGS, **_SHARING}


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
        elif item.source_type == "reviewed_practice":
            tag = " · 仅供练习，不计分"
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
    result = await db.execute(
        select(ChatMessage.citations_json, ChatMessage.created_at)
        .where(
            ChatMessage.thread_id == thread.id,
            ChatMessage.role == "assistant",
            ChatMessage.reply_kind.is_distinct_from("feedback"),
        )
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(1)
    )
    citations, displayed_at = result.first() or ([], None)
    match = next(
        (c for c in citations or [] if c.get("is_question") and c.get("index") == index), None
    )
    if match is None:
        raise APIError(400, 40001, "当前回复里没有这道题，请先查题并核对题号")
    if match.get("source_type") != "web":
        raise APIError(400, 40001, "该题来自本地，仅联网候选题可标记反馈")
    if action in _SHARING:
        displayed = None
        if _SHARING[action]:
            # Only a rating in this numbered list can change the vote seen in this chat.
            command = await db.scalar(
                select(ChatMessage.content)
                .where(
                    ChatMessage.thread_id == thread.id,
                    ChatMessage.role == "user",
                    ChatMessage.created_at > displayed_at,
                    ChatMessage.content.regexp_match(rf"^/({'|'.join(_RATINGS)})[ \t]+{index}$"),
                )
                .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
                .limit(1)
            )
            rating = _RATINGS[command.split()[0][1:]] if command else match.get("feedback")
            displayed = DisplayedVote(match["quote"], match["url"], rating)
        row = await set_contribution(
            db,
            user_id=thread.user_id,
            candidate_id=UUID(match["source_id"]),
            enabled=_SHARING[action],
            displayed=displayed,
        )
        shared = row.shared_at is not None
        text = (
            f"已贡献第 {index} 题，满 3 个账号后进入审核。可发 /撤回贡献 {index}。"
            if shared
            else "已撤回同题在所有岗位的贡献，保留个人评价和已完成的审核结果。"
        )
        return QuestionReply(
            "feedback", text, {"contribution": {"source_id": str(row.id), "shared": shared}}
        )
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
    if value == "useful":
        message += "发送 /抽题 开始练习。"
    if row.shared_at:
        message += f"发送 /撤回贡献 {index} 可停止贡献。"
    elif value:
        message += f"评价仅自己可见。发送 /贡献 {index} 可提交题目、来源域名和评价供汇总审核。"
    else:
        message += "如有贡献，已一并撤回。"
    return QuestionReply(
        "feedback",
        message,
        {"feedback": {"source_id": str(row.id), "value": value}},
    )


async def _practice(
    db: AsyncSession, thread: ChatThread, body: ChatMessageCreateBody
) -> QuestionReply:
    command = re.fullmatch(r"/抽题(?:[ \t]+([^\r\n]+))?", body.content)
    if not command or body.question_search or body.referenced_doc_ids:
        raise APIError(400, 40001, "请单独发送 /抽题，可在后面加岗位名称")
    try:
        title = QuestionDiscovery(role_title=command[1]).role_title if command[1] else None
    except ValidationError:
        raise APIError(400, 40001, "请使用有效的岗位名称") from None
    item, count = await draw_useful(
        db, user_id=thread.user_id, role_key=role_keyword(title).casefold() if title else None
    )
    metadata = {"practice_count": count}
    if item is None:
        label = f"「{title}」" if title else ""
        text = (
            f"{label}还没有标为有用的题。先用 /联网找题 加上岗位名，再用 /有用 加上题号。"
            if not count
            else "正在抽题，请稍后再试。"
        )
        return QuestionReply("practice", text, metadata)
    hint = f"也可以发送 {body.content} 换一题。" if count > 1 else ""
    text = (
        f"「{title or item.role_key}」随手练 · 共 {count} 题\n\n"
        f"1. {item.question_text} [1]\n\n"
        f"可以直接回答。{hint}联网题未经核实，不计入面试成绩。"
    )
    citation = {
        "index": 1,
        "source_type": "web",
        "source_id": str(item.id),
        "is_question": True,
        "title": item.source_title,
        "url": item.source_url,
        "quote": item.question_text,
        "feedback": item.feedback,
        "fetched_at": item.fetched_at.isoformat(),
    }
    return QuestionReply("practice", text, metadata, [citation])


async def question_reply(
    db: AsyncSession,
    *,
    thread: ChatThread,
    body: ChatMessageCreateBody,
) -> QuestionReply | None:
    if body.content.startswith("/抽题"):
        return await _practice(db, thread, body)
    if body.content.startswith(tuple("/" + key for key in _ACTIONS)):
        command = re.fullmatch(r"/(\S+)[ \t]+(10|[1-9])", body.content)
        if (
            not command
            or command[1] not in _ACTIONS
            or body.question_search
            or body.referenced_doc_ids
        ):
            raise APIError(400, 40001, "请单独发送反馈和题号，例如 /有用 2")
        return await _rate(db, thread, command[1], int(command[2]))
    if body.question_search:
        result = await discover_questions(db, user_id=thread.user_id, body=body.question_search)
        return render_questions(result)
    return None
