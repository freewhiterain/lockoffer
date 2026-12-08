from __future__ import annotations

import ipaddress
import socket

import httpx
import pytest

from app.services.jd_fetcher import assert_safe_public_url, fetch_jd_html


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/jobs",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://10.0.0.1/jobs",
        "http://169.254.169.254/latest/meta-data/",
        "http://user:pass@example.com/jobs",
        "http://93.184.216.34:0/jobs",
    ],
)
def test_ssrf_blocks_unsafe_or_unsupported_urls(url: str) -> None:
    with pytest.raises(ValueError):
        assert_safe_public_url(url)


def _public_dns(host: str, port: int, *args, **kwargs):
    try:
        address = str(ipaddress.ip_address(host))
    except ValueError:
        address = "93.184.216.34"
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port))]


@pytest.mark.asyncio
async def test_ssrf_revalidates_redirect_before_following(monkeypatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)
    requested: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/admin"})

    with pytest.raises(ValueError, match="内网或本地"):
        await fetch_jd_html("https://jobs.example/start", transport=httpx.MockTransport(handler))
    assert requested == ["https://jobs.example/start"]


@pytest.mark.asyncio
async def test_ssrf_redirect_limit_is_three(monkeypatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)
    requested: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(302, headers={"Location": f"/hop-{len(requested)}"})

    with pytest.raises(ValueError, match="跳转次数"):
        await fetch_jd_html("https://jobs.example/start", transport=httpx.MockTransport(handler))
    assert len(requested) == 4


@pytest.mark.asyncio
async def test_ssrf_fetch_rejects_body_over_two_mib(monkeypatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * (2 * 1024 * 1024 + 1))

    with pytest.raises(ValueError, match="2 MiB"):
        await fetch_jd_html("https://jobs.example/large", transport=httpx.MockTransport(handler))




