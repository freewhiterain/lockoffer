"""Run the backend checks against a disposable PostgreSQL database on loopback."""

import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

API = Path(__file__).resolve().parents[1]
IMAGE = "pgvector/pgvector:pg16"
DATABASE = "lockoffer_test"


def check(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "ruff", *args, "."], cwd=API, check=True)


def prepare_database(container: str) -> str:
    command = ["docker", "exec", container]
    for _ in range(60):
        if (
            subprocess.run(
                [*command, "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", DATABASE],
                stdout=subprocess.DEVNULL,
            ).returncode
            == 0
        ):
            break
        time.sleep(0.5)
    else:
        raise TimeoutError("Temporary PostgreSQL instance did not start")
    subprocess.run(
        [*command, "psql", "-X", "-U", "postgres", "-d", DATABASE, "-c", "CREATE EXTENSION vector"],
        check=True,
    )
    binding = subprocess.check_output(["docker", "port", container, "5432/tcp"], text=True)
    host, _, port = binding.strip().partition(":")
    if host != "127.0.0.1" or not port.isdecimal():
        raise RuntimeError("Expected a loopback Docker port")
    return port


def run_tests(storage: str) -> int:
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
        environment = dict(
            os.environ,
            APP_ENV="test",
            DEMO_MODE="true",
            DATABASE_URL=url,
            DATABASE_URL_TEST=url,
            SECRET_KEY=secrets.token_hex(32),
            INTERNAL_RENDER_TOKEN=secrets.token_hex(32),
            LLM_PROVIDER="mock",
            LLM_API_KEY="",
            SPEECH_PROVIDER="mock",
            QWEN_REALTIME_USER_IDS="[]",
            DASHSCOPE_API_KEY="",
            EMBEDDING_API_KEY="",
            QUESTION_SEARCH_URL="",
            STORAGE_PROVIDER="local",
            LOCAL_STORAGE_DIR=storage,
            PYTHONUTF8="1",
        )
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short", *sys.argv[1:]],
            cwd=API,
            env=environment,
        ).returncode
    finally:
        subprocess.run(["docker", "stop", "-t", "3", container], check=True)


if __name__ == "__main__":
    check("check")
    check("format", "--check")
    with tempfile.TemporaryDirectory(prefix="lockoffer-tests-") as storage:
        sys.exit(run_tests(storage))
