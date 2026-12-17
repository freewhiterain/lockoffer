"""Review opted-in question summaries locally using the operator's DB access."""

import argparse
import asyncio
import json
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models import QuestionReview
from app.schemas.question_review import review_request
from app.services.interview_engine.question_editor import ReviewConflict, apply_review
from app.services.interview_engine.question_pool import pending_questions
from app.services.memory_engine.taxonomy import TAXONOMY


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="仅供题库维护者在服务端审核。")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("pending", "history"):
        listing = commands.add_parser(name)
        listing.add_argument("--limit", type=int, default=30)
        listing.add_argument("--offset", type=int, default=0)
    topics = commands.add_parser("topics")
    topics.add_argument("--query", default="")
    decide = commands.add_parser("decide")
    decide.add_argument("--input", required=True, type=Path, help="单份 UTF-8 JSON 审核决定")
    args = parser.parse_args(argv)
    if args.command in ("pending", "history") and not (1 <= args.limit <= 100 and args.offset >= 0):
        parser.error("limit 范围 1 到 100，offset 必须非负")
    return args


async def execute(db: AsyncSession, args: argparse.Namespace) -> dict:
    if args.command == "topics":
        return {
            "items": [
                {
                    "topic_key": key,
                    "topic_label": topic.topic_label,
                    "role_category": topic.role_category,
                }
                for key, topic in sorted(TAXONOMY.items())
                if args.query.casefold()
                in f"{key} {topic.topic_label} {topic.role_category}".casefold()
            ]
        }
    if args.command == "pending":
        return {"items": await pending_questions(db, limit=args.limit, offset=args.offset)}
    if args.command == "history":
        rows = await db.scalars(
            select(QuestionReview)
            .order_by(QuestionReview.reviewed_at.desc(), QuestionReview.id)
            .offset(args.offset)
            .limit(args.limit)
        )
        return {
            "items": [
                {
                    "review_id": row.id,
                    "fingerprint": row.fingerprint,
                    "reviewed_at": row.reviewed_at,
                    "decision": row.decision,
                    "reason": row.reason,
                    "signals": row.signals,
                    "role_key": row.role_key,
                    "bank_question_id": row.bank_question_id,
                    "practice_text": row.practice_text,
                }
                for row in rows
            ]
        }
    request = review_request.validate_json(args.input.read_text(encoding="utf-8-sig"))
    async with db.begin():
        row = await apply_review(db, request)
        return {
            "review_id": row.id,
            "decision": row.decision,
            "bank_question_id": row.bank_question_id,
        }


async def run(args: argparse.Namespace) -> dict:
    async with AsyncSessionLocal() as db:
        return await execute(db, args)


def main() -> None:
    args = parse_args()
    try:
        result = asyncio.run(run(args))
    except ValidationError as exc:
        problems = exc.errors(include_input=False, include_url=False, include_context=False)
        raise SystemExit(json.dumps(problems, ensure_ascii=False)) from None
    except ReviewConflict as exc:
        raise SystemExit(str(exc)) from None
    except (SQLAlchemyError, OSError, ValueError, RuntimeError) as exc:
        raise SystemExit(
            f"执行失败，请检查文件、数据库和向量服务（{type(exc).__name__}）"
        ) from None
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
