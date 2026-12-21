"""Opt-in live benchmark. No database, user data, speech calls or model-based judge."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings
from app.providers.llm import GRADING_TIMEOUT_SECONDS, OpenAICompatibleProvider, create_llm_provider
from scripts.interview_bench.grading import Observation, grade
from scripts.interview_bench.metrics import check_repeatability, compare_answers, summarize
from scripts.interview_bench.suite import ROOT, Group, fingerprint

COUNTERS = (
    "total_tokens",
    "prompt_tokens",
    "completion_tokens",
    "prompt_cache_hit_tokens",
    "prompt_cache_miss_tokens",
)


class Calls:
    """Hooks on a dedicated, sequential client. Discard request bodies and reasoning."""

    def __init__(self, journal: Path | None = None) -> None:
        self.items: list[dict[str, Any]] = []
        self.journal = journal

    def save(self, item: dict[str, Any]) -> None:
        """Keep completed samples if the CLI is interrupted between paid calls."""
        if self.journal:
            with self.journal.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(item, ensure_ascii=False) + "\n")

    async def sent(self, request: httpx.Request) -> None:
        request.headers.pop("Cookie", None)
        self.items.append({})

    async def received(self, response: httpx.Response) -> None:
        call = self.items[-1]
        call["status"] = response.status_code
        if not response.is_success:
            return
        await response.aread()
        try:
            data = response.json()
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        usage = data.get("usage")
        if isinstance(usage, dict):
            for key in COUNTERS:
                if type(usage.get(key)) is int and usage[key] >= 0:
                    call[key] = usage[key]
        if isinstance(data.get("model"), str):
            call["model"] = data["model"][:100]


def revision() -> str:
    try:

        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL, text=True
            ).strip()

        return git("rev-parse", "--short", "HEAD") + (
            "+dirty" if git("status", "--porcelain") else ""
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


async def _run(
    groups: list[Group], repeat: int, provider: OpenAICompatibleProvider, calls: Calls
) -> tuple[list[dict[str, Any]], int, int]:
    rows = []
    ordered = pairs = 0
    stopped = False
    for run in range(1, repeat + 1):
        for group in groups:
            batch = []
            for case in group.cases:
                calls.items = []
                if stopped:
                    obs = Observation(error="NotRun", issues=["服务拒绝请求，后续样本未运行"])
                else:
                    obs = await grade(provider, group, case)
                    stopped = obs.error in {"HTTP 401", "HTTP 403", "HTTP 402", "HTTP 429"}
                obs.calls = calls.items
                batch.append(obs.row(group, case, run))
                calls.save(batch[-1])
                print(run, group.id, case.id, obs.error or obs.score, obs.latencies_ms, flush=True)
            better, count = compare_answers(group, batch)
            ordered += better
            pairs += count
            rows.extend(batch)
    return rows, ordered, pairs


async def run_live(
    groups: list[Group], mode: str, repeat: int, journal: Path | None = None
) -> dict[str, Any]:
    settings = get_settings()
    if (
        settings.llm_provider != "openai_compatible"
        or not settings.llm_api_key.get_secret_value().strip()
    ):
        raise ValueError("live benchmark requires configured LLM_PROVIDER and LLM_API_KEY")
    if mode not in ("text", "voice") or not 1 <= repeat <= 5:
        raise ValueError("invalid mode or repeat count")
    start = datetime.now(UTC).isoformat(timespec="seconds")
    commit = revision()
    calls = Calls(journal)
    calls.save(
        dict(
            version=1,
            suite_hash=fingerprint(groups),
            revision=commit,
            created_at=start,
            model=settings.llm_model_fast,
            mode=mode,
            repeat=repeat,
        )
    )
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(GRADING_TIMEOUT_SECONDS, connect=8.0, pool=5.0),
        event_hooks={"request": [calls.sent], "response": [calls.received]},
    ) as client:
        provider = create_llm_provider(settings, http_client=client)
        if not isinstance(provider, OpenAICompatibleProvider):
            raise ValueError("a real model is required")
        if mode == "voice":
            provider = provider.for_live_turn()
        rows, ordered, pairs = await _run(groups, repeat, provider, calls)
    unstable = check_repeatability(rows)
    return dict(
        version=1,
        suite_hash=fingerprint(groups),
        revision=commit,
        created_at=start,
        model=settings.llm_model_fast,
        mode=mode,
        repeat=repeat,
        summary=summarize(rows, ordered, pairs, unstable),
        rows=rows,
    )
