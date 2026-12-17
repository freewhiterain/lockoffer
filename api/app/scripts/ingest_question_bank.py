from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from app.core.database import AsyncSessionLocal
from app.services.interview_engine.question_bank import upsert_question_bank_items


def parse_questions(raw_text: str) -> list[dict[str, Any]]:
    """Accept a JSON object, array, or a stream of JSONL records."""
    text = raw_text.removeprefix("\ufeff")
    if not text.strip():
        return []
    try:
        documents = [json.loads(text)]
    except json.JSONDecodeError as exc:
        if exc.msg != "Extra data":
            raise
        documents = []
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    documents.append(json.loads(line))
                except json.JSONDecodeError as error:
                    raise ValueError(f"Invalid JSONL at line {number}: {error.msg}") from None

    items: list[dict[str, Any]] = []
    for document in documents:
        rows = document.get("questions", [document]) if isinstance(document, dict) else document
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("Expected a question object or a list of question objects")
        items.extend(rows)
    return items


async def ingest_questions(items: list[dict[str, Any]]) -> int:
    async with AsyncSessionLocal() as session:
        count = await upsert_question_bank_items(session, items, batch_size=32)
        await session.commit()
        return count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotently import refined question_bank JSON/JSONL into PostgreSQL."
    )
    parser.add_argument("--input", type=Path, help="Path to JSON or JSONL file")
    parser.add_argument("--stdin", action="store_true", help="Read JSON or JSONL from stdin")
    args = parser.parse_args()

    raw_text: str
    if args.stdin:
        raw_text = sys.stdin.read()
    elif args.input:
        raw_text = args.input.read_text(encoding="utf-8")
    else:
        raise SystemExit("Provide --input <file> or --stdin")

    try:
        items = parse_questions(raw_text)
        upserted = asyncio.run(ingest_questions(items)) if items else 0
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(f"DONE: upserted={upserted}", flush=True)


if __name__ == "__main__":
    main()
