"""Read question excerpts from a configured SearXNG instance. Never fetch result URLs."""

import asyncio
import hashlib
import html
import ipaddress
import json
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.schemas.question_search import QuestionDiscovery

_UNSAFE = re.compile(
    r"[<>\[\]{}|\x00-\x1f\x7f\\\u202a-\u202e\u2066-\u2069]|"
    r"https?://|www\.|@|忽略.{0,10}指令|系统提示|加群|加微信|点击下载|"
    r"ignore.{0,30}instructions|system prompt|\d{8,}",
    re.I,
)
_INTERVIEW = re.compile(r"面试|面经|笔试|interview", re.I)
_START = re.compile(r"^(?:[0-9]{1,3}\s*(?:[、)）]|[.．:：](?!\d))|[①-⑳]|Q\d*[:：])\s*", re.I)
_META = re.compile(
    r"面试题|面试(官)?(会问|考|的?建议|什么|技巧)|你们面试|这些.*刷过吗|有没有人|求职成长"
)
_QUESTION_PREFIX = re.compile(r'^(?:.{0,50}面试(?:题|[^:：]{1,16}的题)|问题)[:：]\s*[“「"]?')


# Ignore stand-alone requests for resources, not questions *about* an approach.
_SOCIAL_REQUEST = re.compile(
    r"(?:请问[，,]?)?(?:你|大家|谁|有大佬|有同学|有朋友)?(?:可以|能否|能不能|能|可否)?"
    r"(?:给我|帮我)?(?:分享|提供|推荐|说说|发)(?:一下|下|一些|一份)?"
    r"(?:你的|您的|自己的)?(?:想法|看法|面试资料|复习资料|面试资源|题库链接|内推码)(?:吗|么|呢)?[?？]"
)
_PREFACES = ("请问一下", "请问", "请教一下", "请教")


def social_request(text: str) -> bool:
    return bool(_SOCIAL_REQUEST.fullmatch(text.strip()))


def prompt_body(text: str) -> str:
    """Group polite variants only. Keep the source text and voting identity intact."""
    for prefix in _PREFACES:
        if text.startswith(prefix):
            return text[len(prefix) :].lstrip(" ，,")
    return text


def prompt_fingerprints(text: str) -> set[str]:
    body = prompt_body(text)
    return {fingerprint(body), *(fingerprint(prefix + body) for prefix in _PREFACES)}


class SearchUnavailable(Exception):
    """Failures here must not abort an otherwise usable local answer."""


def role_keyword(label: str) -> str:
    short = re.sub(r"^(?:初级|中级|高级|资深|校招|实习)\s*", "", label)
    short = re.sub(r"\s*(?:工程师|实习生|专员|岗位)$", "", short).strip()
    return short if len(short) >= 2 else label


def keyword_pattern(keyword: str) -> str:
    """Shared Python/PostgreSQL literal match. Java开发 is valid, JavaScript is distinct."""
    prefix = r"(^|[^a-zA-Z0-9])" if keyword[0].isascii() else ""
    suffix = r"($|[^a-zA-Z0-9])" if keyword[-1].isascii() else ""
    return prefix + r"\s+".join(re.escape(word) for word in keyword.split()) + suffix


def fingerprint(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return hashlib.sha256(re.sub(r"[\s?。,!]+", "", normalized).encode()).hexdigest()


@dataclass(frozen=True)
class WebQuestion:
    question_text: str
    source_title: str
    source_url: str

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.question_text)


def _public_link(value: str) -> bool:
    if len(value) > 2048 or re.search(r"[\x00-\x20<>\\\x7f]", value):
        return False
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").rstrip(".")
        if (
            parts.scheme not in ("https", "http")
            or parts.username is not None
            or parts.port not in (None, 80, 443)
        ):
            return False
    except ValueError:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return bool(
            re.fullmatch(r"[\w.-]+\.[a-z]{2,}", host)
            and not host.endswith((".local", ".internal", ".localhost"))
        )


def question_lines(text: str) -> list[str]:
    """Keep complete questions only, without inventing missing words in a truncated snippet."""
    lines = []
    for segment in re.split(r"(?<=[?？])|[\n。；;·…！]|\.\.\.", text):
        segment = _QUESTION_PREFIX.sub("", segment.strip())
        line = _START.sub("", segment)
        if (
            line.endswith(("?", "？"))
            and 8 <= len(line) <= 120
            and not _UNSAFE.search(line)
            and not _META.search(line)
        ):
            lines.append(line)
    return lines


def extract_questions(results: list, *, keyword: str) -> list[WebQuestion]:
    seen: dict[str, WebQuestion] = {}
    term = re.compile(keyword_pattern(keyword), re.I)
    for item in results[:50]:
        if not isinstance(item, dict):
            continue
        url, title, snippet = (item.get(k, "") for k in ("url", "title", "content"))
        fields = (url, title, snippet)
        if not all(isinstance(s, str) and not re.search(r"[\ud800-\udfff]", s) for s in fields):
            continue
        if not _public_link(url):
            continue
        title = html.unescape(title).strip()[:180]
        snippet = html.unescape(snippet[:1200])
        text = title + "\n" + snippet
        if (
            not title
            or _UNSAFE.search(title)
            or not _INTERVIEW.search(text)
            or not term.search(text)
        ):
            continue
        # A question mark in a career article headline is often rhetorical.
        # Only use a headline as a prompt if it has its own interview context.
        prompts = text if _INTERVIEW.search(title) else snippet.removeprefix(title)
        added = 0
        for line in question_lines(prompts):
            key = fingerprint(prompt_body(line))
            if social_request(line) or key in seen:
                continue
            seen[key] = WebQuestion(line, title, url)
            added += 1
            if added == 2:
                break
    return list(seen.values())[:20]


class QuestionSearch:
    def __init__(self, base_url: str, *, transport: httpx.AsyncBaseTransport | None = None):
        self.url = base_url.rstrip("/") + "/search"
        self.transport = transport

    async def search(self, keyword: str) -> list[WebQuestion]:
        # Validate the actual outgoing keyword, including callers outside HTTP.
        try:
            keyword = QuestionDiscovery(role_title=keyword).role_title
        except ValueError:
            raise SearchUnavailable from None
        suffix = "面试题" if re.search(r"[\u4e00-\u9fff]", keyword) else "interview questions"
        params = {"q": f'"{keyword}" {suffix}', "format": "json", "language": "all"}
        try:
            async with (
                asyncio.timeout(7),
                httpx.AsyncClient(
                    timeout=6, trust_env=False, follow_redirects=False, transport=self.transport
                ) as client,
                client.stream("POST", self.url, data=params) as response,
            ):
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > 1_000_000:
                        raise SearchUnavailable
                    body.extend(chunk)
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise SearchUnavailable
            if not data["results"] and data.get("unresponsive_engines"):
                raise SearchUnavailable
            return extract_questions(data["results"], keyword=keyword)
        except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError, RecursionError):
            raise SearchUnavailable from None
