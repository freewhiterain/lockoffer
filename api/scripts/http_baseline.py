"""Measure a disposable, seeded API on loopback. No live providers or existing stack.

From api/: uv run --locked python -m scripts.http_baseline --out ../baseline.json
The same demo session is reused for all tracks. One warm-up per client slot is
excluded. P50/P95 use successful HTTP requests only; throughput includes time
spent on failures. This is a small local comparison, not a capacity estimate.
"""

import argparse
import asyncio
import json
import math
import multiprocessing
import os
import secrets
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import uvicorn

from scripts.check_backend import API, DATABASE, IMAGE, prepare_database

ROUTES = {
    "health": ("health", None),
    "dashboard": ("dashboard/overview", None),
    "search": ("search", {"query": "后端"}),
}


@contextmanager
def _database():
    password = secrets.token_hex(24)
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--detach",
            "--tmpfs",
            "/var/lib/postgresql/data",
            "-p",
            "127.0.0.1::5432",
            "-e",
            f"POSTGRES_DB={DATABASE}",
            "-e",
            "POSTGRES_PASSWORD",
            IMAGE,
        ],
        env={**os.environ, "POSTGRES_PASSWORD": password},
        text=True,
    ).strip()
    try:
        port = prepare_database(container)
        url = f"postgresql+asyncpg://postgres:{password}@127.0.0.1:{port}/{DATABASE}"
        with tempfile.TemporaryDirectory(prefix="lockoffer-baseline-") as storage:
            yield dict(
                APP_ENV="test",
                DEMO_MODE="true",
                DATABASE_URL=url,
                DATABASE_URL_TEST=url,
                SECRET_KEY=secrets.token_hex(32),
                INTERNAL_RENDER_TOKEN=secrets.token_hex(32),
                STORAGE_PROVIDER="local",
                LOCAL_STORAGE_DIR=storage,
                LLM_PROVIDER="mock",
                SPEECH_PROVIDER="mock",
                LLM_API_KEY="",
                EMBEDDING_API_KEY="",
                EMBEDDING_DIM="1024",
                DASHSCOPE_API_KEY="",
                QWEN_REALTIME_USER_IDS="[]",
                QUESTION_SEARCH_URL="",
                PYTHONUTF8="1",
            )
    finally:
        subprocess.run(["docker", "stop", "-t", "3", container], check=True)


def _serve(listener: socket.socket, env: dict[str, str]) -> None:
    os.environ.update(env)
    config = uvicorn.Config("app.main:app", log_level="critical", access_log=False)
    uvicorn.Server(config).run(sockets=[listener])


@contextmanager
def _server(env: dict[str, str]):
    for command in (["alembic", "upgrade", "head"], ["app.seeds.demo_seed"]):
        subprocess.run(
            [sys.executable, "-m", *command],
            env={**os.environ, **env},
            cwd=API,
            capture_output=True,
            check=True,
            timeout=90,
        )
    # Bind before spawning so a competing process cannot grab the selected port.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        process = multiprocessing.get_context("spawn").Process(target=_serve, args=(listener, env))
        process.start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1/"
        finally:
            process.terminate()
            process.join(timeout=5)
            if process.is_alive():
                process.kill()
                process.join()


async def _request(client: httpx.AsyncClient, route: str) -> float | None:
    path, body = ROUTES[route]
    start = time.perf_counter()
    try:
        response = await client.request("GET" if body is None else "POST", path, json=body)
        elapsed = (time.perf_counter() - start) * 1000
        if response.status_code != 200:
            return None
        envelope = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(envelope, dict) or envelope.get("code") != 0:
        return None
    data = envelope.get("data")
    if not isinstance(data, dict):
        return None
    if route == "health":
        return elapsed if data.get("status") == "healthy" else None
    if route == "dashboard":
        cards = data.get("quick_cards")
        return elapsed if isinstance(cards, dict) and "resumes" in cards else None
    items = data.get("items")
    return elapsed if isinstance(items, list) and items else None


async def measure(client: httpx.AsyncClient, route: str, samples: int, concurrency: int) -> dict:
    async def batch(count: int):
        return await asyncio.gather(*(_request(client, route) for _ in range(count)))

    await batch(concurrency)
    started = time.perf_counter()
    successes = []
    for offset in range(0, samples, concurrency):
        results = await batch(min(concurrency, samples - offset))
        successes.extend(value for value in results if value is not None)
    elapsed = time.perf_counter() - started
    successes.sort()
    return dict(
        route=route,
        concurrency=concurrency,
        requests=samples,
        failures=samples - len(successes),
        ok_per_second=round(len(successes) / elapsed, 2),
        p50_ms=round(statistics.median(successes), 2) if successes else None,
        p95_ms=round(successes[math.ceil(0.95 * len(successes)) - 1], 2) if successes else None,
    )


async def _run(url: str, samples: int, concurrency: int) -> list[dict]:
    async with httpx.AsyncClient(base_url=url, timeout=5, trust_env=False) as client:
        for _ in range(100):
            try:
                if (await client.get("health", timeout=1)).is_success:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError("API startup failed")
        login = await client.post("auth/demo-login")
        token = login.raise_for_status().json()["data"]["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        return [
            await measure(client, route, samples, level)
            for level in sorted({1, concurrency})
            for route in ROUTES
        ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new JSON file")
    parser.add_argument("--concurrency", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--samples", type=int, default=40)
    args = parser.parse_args(argv)
    if not args.concurrency <= args.samples <= 100:
        parser.error("samples must be between concurrency and 100")
    if args.out.exists():
        parser.error("choose a new output file")
    try:
        with _database() as env, _server(env) as url:
            rows = asyncio.run(_run(url, args.samples, args.concurrency))
        with args.out.open("x", encoding="utf8") as output:
            json.dump(
                {"fixture": "demo", "image": IMAGE, "provider": "mock", "results": rows},
                output,
                indent=2,
            )
        print(json.dumps(rows))
        return int(any(row["failures"] for row in rows))
    except (
        OSError,
        subprocess.SubprocessError,
        RuntimeError,
        httpx.HTTPError,
        KeyError,
        ValueError,
    ) as exc:
        print(f"Baseline failed ({type(exc).__name__}). Check Docker and the output path.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
