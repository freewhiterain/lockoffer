from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from app.core.database import AsyncSessionLocal
from app.services.interview_engine.question_bank import upsert_question_bank_items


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
    parser.add_argument("--stdin", action="store_true", help="Read JSONL from stdin")
    args = parser.parse_args()

    raw_text: str
    if args.stdin:
        raw_text = sys.stdin.read()
    elif args.input:
        raw_text = args.input.read_text(encoding="utf-8")
    else:
        raise SystemExit("Provide --input <file> or --stdin")

    stripped = raw_text.strip()
    if not stripped:
        print("DONE: upserted=0", flush=True)
        return

    items: list[dict[str, Any]]
    if stripped.startswith("["):
        items = json.loads(stripped)
    elif stripped.startswith("{") and "\n" not in stripped:
        parsed = json.loads(stripped)
        items = parsed.get("questions", [parsed]) if isinstance(parsed, dict) else []
    else:
        items = []
        for line in stripped.splitlines():
            line = line.strip()
            if not line:
                continue
            parsed = json.loads(line)
            if isinstance(parsed, dict) and "questions" in parsed and isinstance(
                parsed["questions"], list
            ):
                items.extend(parsed["questions"])
            elif isinstance(parsed, dict):
                items.append(parsed)

    upserted = asyncio.run(ingest_questions(items))
    print(f"DONE: upserted={upserted}", flush=True)


if __name__ == "__main__":
    main()
