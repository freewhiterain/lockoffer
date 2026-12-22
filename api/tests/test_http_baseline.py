"""Check the baseline driver without starting Docker or talking to an external service."""

import asyncio
import json
import subprocess

import httpx
import pytest

from scripts import http_baseline as baseline


async def test_sample_volume_excludes_warmups_and_bounds_concurrency():
    running = peak = total = 0

    async def reply(request):
        nonlocal running, peak, total
        running += 1
        total += 1
        peak = max(peak, running)
        await asyncio.sleep(0)
        running -= 1
        assert request.method == "POST"
        assert request.url.path == "/api/v1/search"
        return httpx.Response(200, json={"code": 0, "data": {"items": [{"title": "private"}]}})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(reply), base_url="http://127.0.0.1/api/v1/"
    ) as client:
        stats = await baseline.measure(client, "search", samples=10, concurrency=3)
    assert peak == 3 and total == 13
    assert stats["requests"] == 10 and stats["failures"] == 0
    assert stats["ok_per_second"] > 0
    assert stats["p95_ms"] >= stats["p50_ms"] >= 0
    assert "private" not in json.dumps(stats)


async def test_transport_http_and_business_failures_are_counted_and_redacted():
    results = iter(
        [
            httpx.Response(200, json={"code": 0, "data": {"status": "healthy"}}),  # warm-up
            httpx.Response(401, text="private"),
            httpx.Response(200, text="private"),
            httpx.Response(200, json={"code": 50001, "data": {"status": "healthy"}}),
            httpx.Response(200, json={"code": 0, "data": {}}),
        ]
    )

    def respond(request):
        if result := next(results, None):
            return result
        raise httpx.ReadTimeout("private")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), base_url="http://127.0.0.1/api/v1/"
    ) as client:
        stats = await baseline.measure(client, "health", samples=5, concurrency=1)
    assert stats["failures"] == 5
    assert stats["p50_ms"] is None and stats["p95_ms"] is None
    assert stats["ok_per_second"] == 0
    assert "private" not in json.dumps(stats)


def test_database_is_disposable_and_child_environment_ignores_provider_config(monkeypatch):
    monkeypatch.setenv("DATABASE_URL_TEST", "existing")
    monkeypatch.setenv("LLM_API_KEY", "private")
    calls = []

    def start(args, **kwargs):
        assert "127.0.0.1::5432" in args and "--tmpfs" in args and "--rm" in args
        return "temporary"

    monkeypatch.setattr(subprocess, "check_output", start)
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(baseline, "prepare_database", lambda _: "54999")
    with pytest.raises(RuntimeError, match="interrupted"), baseline._database() as env:
        assert env["DATABASE_URL"] == env["DATABASE_URL_TEST"]
        assert env["DATABASE_URL"].endswith("@127.0.0.1:54999/lockoffer_test")
        assert env["LLM_PROVIDER"] == env["SPEECH_PROVIDER"] == "mock"
        assert not any(
            env[key]
            for key in (
                "LLM_API_KEY",
                "EMBEDDING_API_KEY",
                "DASHSCOPE_API_KEY",
                "QUESTION_SEARCH_URL",
            )
        )
        raise RuntimeError("interrupted")
    assert calls == [["docker", "stop", "-t", "3", "temporary"]]


@pytest.mark.parametrize("args", [["--concurrency", "9"], ["--samples", "101"], ["--samples", "0"]])
def test_command_rejects_large_or_empty_runs_before_starting_containers(args, tmp_path):
    with pytest.raises(SystemExit) as stopped:
        baseline.main([*args, "--out", str(tmp_path / "result.json")])
    assert stopped.value.code == 2


def test_command_does_not_replace_an_existing_report(tmp_path):
    report = tmp_path / "baseline.json"
    report.write_text("original", encoding="utf8")
    with pytest.raises(SystemExit) as stopped:
        baseline.main(["--out", str(report)])
    assert stopped.value.code == 2
    assert report.read_text(encoding="utf8") == "original"


async def test_authorized_requests_stay_on_loopback_and_do_not_record_user_data(monkeypatch):
    client_type = httpx.AsyncClient
    paths = []

    def respond(request):
        assert request.url.host == "127.0.0.1"
        paths.append(request.url.path)
        if request.url.path.endswith("demo-login"):
            payload = {"access_token": "private"}
        elif request.url.path.endswith("health"):
            payload = {"status": "healthy"}
        else:
            assert request.headers["Authorization"] == "Bearer private"
            payload = {"quick_cards": {"resumes": "private"}, "items": ["private"]}
        return httpx.Response(200, json={"code": 0, "data": payload})

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        return client_type(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    rows = await baseline._run("http://127.0.0.1/api/v1/", samples=4, concurrency=2)
    assert len(rows) == 6 and all(r["failures"] == 0 for r in rows)
    assert paths.count("/api/v1/auth/demo-login") == 1
    assert paths.count("/api/v1/dashboard/overview") == paths.count("/api/v1/search") == 11
    assert "private" not in json.dumps(rows)


def test_ramp_hits_requested_peak_and_ends_with_serial_recovery():
    assert baseline._levels(8, True) == [1, 2, 4, 8, 1]
    assert baseline._levels(5, True) == [1, 2, 4, 5, 1]
    assert baseline._levels(4, False) == [1, 4]
    assert baseline._levels(1, False) == [1]
    with pytest.raises(SystemExit):
        baseline.main(["--ramp", "--concurrency", "1", "--out", "unused.json"])


@pytest.mark.parametrize("failures,rounds", [(0, 1), (1, 2), (4, 3)])
async def test_recovery_requires_all_routes_in_the_same_round(monkeypatch, failures, rounds):
    requests = []

    async def request(client, route):
        requests.append(route)
        if route == "search" and requests.count(route) <= failures:
            return None
        return 0.0

    monkeypatch.setattr(baseline, "_request", request)
    result = await baseline._recovery(None)
    assert result["rounds"] == rounds
    assert (result["ready_ms"] is None) == (failures >= rounds)
    for name in baseline.ROUTES:
        assert requests.count(name) == rounds
