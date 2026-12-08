from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable
from urllib.parse import urljoin, urlsplit

import httpx

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
FETCH_TIMEOUT_SECONDS = 8.0
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _is_public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_reserved
        and not ip.is_multicast
        and not ip.is_unspecified
    )


def _resolved_addresses(hostname: str, port: int) -> Iterable[str]:
    try:
        results = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as error:
        raise ValueError("招聘链接域名无法解析") from error
    addresses = [result[4][0] for result in results]
    if not addresses:
        raise ValueError("招聘链接域名无法解析")
    return addresses


def assert_safe_public_url(url: str) -> str:
    """Validate a JD URL and reject DNS results that can reach local networks."""
    try:
        parsed = urlsplit(url)
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    except ValueError as error:
        raise ValueError("仅支持合法的 http/https 招聘链接") from error

    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise ValueError("仅支持合法的 http/https 招聘链接")
    if not 1 <= port <= 65535:
        raise ValueError("招聘链接端口无效")

    for address in _resolved_addresses(parsed.hostname, port):
        if not _is_public_ip(address):
            raise ValueError("出于安全原因禁止访问内网或本地地址")
    return url


async def fetch_jd_html(
    url: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, str, bytes]:
    """Fetch at most 2 MiB, manually validating each of up to three redirects."""
    current_url = url
    redirects = 0
    timeout = httpx.Timeout(FETCH_TIMEOUT_SECONDS)
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        transport=transport,
        headers={"User-Agent": "LockOffer-JD-Fetcher/1.0"},
    ) as client:
        while True:
            assert_safe_public_url(current_url)
            async with client.stream("GET", current_url) as response:
                if response.status_code in _REDIRECT_STATUSES:
                    if redirects >= MAX_REDIRECTS:
                        raise ValueError("招聘链接跳转次数过多，请直接复制 JD 文本粘贴")
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError("招聘页面返回了无效跳转，请直接复制 JD 文本粘贴")
                    current_url = urljoin(current_url, location)
                    redirects += 1
                    continue

                if response.status_code in {401, 403}:
                    raise ValueError("该招聘页需要登录，请直接复制 JD 文本粘贴")
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as error:
                    raise ValueError("招聘页面暂时无法读取，请直接复制 JD 文本粘贴") from error

                chunks: list[bytes] = []
                received = 0
                async for chunk in response.aiter_bytes():
                    received += len(chunk)
                    if received > MAX_RESPONSE_BYTES:
                        raise ValueError("招聘页面超过 2 MiB，已停止读取")
                    chunks.append(chunk)
                content_type = response.headers.get("content-type", "")
                return str(response.url), content_type, b"".join(chunks)


class _VisibleTextParser(__import__("html.parser", fromlist=["HTMLParser"]).HTMLParser):
    _hidden_tags = {"script", "style", "noscript", "svg", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._hidden_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        del attrs
        if tag.lower() in self._hidden_tags:
            self._hidden_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._hidden_tags and self._hidden_depth:
            self._hidden_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden_depth and data.strip():
            self.parts.append(data.strip())


def extract_jd_text(content: bytes, content_type: str = "") -> str:
    """Decode a fetched page and return visible text without active markup."""
    import re

    match = re.search(r"charset\s*=\s*['\"]?([^;\s'\"]+)", content_type, re.IGNORECASE)
    encodings = [match.group(1) if match else "utf-8", "utf-8", "gb18030"]
    decoded = ""
    for encoding in dict.fromkeys(encodings):
        try:
            decoded = content.decode(encoding)
            break
        except (LookupError, UnicodeDecodeError):
            continue
    if not decoded:
        decoded = content.decode("utf-8", errors="replace")
    if "html" not in content_type.lower() and "<html" not in decoded[:500].lower():
        return "\n".join(line.strip() for line in decoded.splitlines() if line.strip())

    parser = _VisibleTextParser()
    parser.feed(decoded)
    return "\n".join(parser.parts)
