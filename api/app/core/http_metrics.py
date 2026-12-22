"""Observe HTTP at the ASGI boundary without buffering or inspecting payloads."""

import asyncio
import json
import logging
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("uvicorn.error.lockoffer.http")
_request_id: ContextVar[str | None] = ContextVar("http_request_id", default=None)
_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}


def current_request_id() -> str | None:
    """Internal correlation ID for work started by this request."""
    return _request_id.get()


def _route(scope: Scope) -> str:
    # With nested routers, recent FastAPI keeps the prefix on the effective route.
    # Never fall back to the incoming URL, including for 404 and preflight requests.
    route = scope.get("fastapi", {}).get("effective_route_context") or scope.get("route")
    return getattr(route, "path_format", None) or "unmatched"


@dataclass(slots=True)
class _Exchange:
    request_id: str = field(default_factory=lambda: f"req_{uuid4().hex[:16]}")
    start: float = field(default_factory=lambda: perf_counter())
    status: int | None = None
    headers_ms: float | None = None
    first_body_ms: float | None = None
    duration_ms: float | None = None
    disconnected: bool = False

    def elapsed(self) -> float:
        return round(1000 * (perf_counter() - self.start), 3)

    def delivered(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.headers_ms = self.elapsed()
        elif message["type"] == "http.response.body":
            if self.first_body_ms is None and message.get("body"):
                self.first_body_ms = self.elapsed()
            if not message.get("more_body", False):
                self.duration_ms = self.elapsed()

    def record(self, scope: Scope, outcome: str) -> None:
        app_ms = self.elapsed()
        method = scope.get("method")
        event = {
            "event": "http.request",
            "request_id": self.request_id,
            "method": method if method in _METHODS else "OTHER",
            "route": _route(scope),
            "status": self.status,
            "outcome": "disconnected" if self.disconnected else outcome,
            "headers_ms": self.headers_ms,
            "first_body_ms": self.first_body_ms,
            # Response duration excludes Starlette background tasks.
            "duration_ms": self.duration_ms if self.duration_ms is not None else app_ms,
            "app_ms": app_ms,
        }
        logger.info(json.dumps(event, separators=(",", ":")), extra={"http": event})


class HttpMetricsMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        exchange = _Exchange()
        scope.setdefault("state", {})["request_id"] = exchange.request_id

        async def read() -> Message:
            message = await receive()
            if message["type"] == "http.disconnect" and exchange.duration_ms is None:
                exchange.disconnected = True
            return message

        async def emit(message: Message) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                MutableHeaders(scope=message)["X-Request-ID"] = exchange.request_id
            try:
                await send(message)
            except OSError:
                exchange.disconnected = True
                raise
            exchange.delivered(message)

        token = _request_id.set(exchange.request_id)
        outcome = "error"
        try:
            await self.app(scope, read, emit)
            outcome = "completed" if exchange.duration_ms is not None else "incomplete"
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except ClientDisconnect:
            outcome = "disconnected"
            raise
        finally:
            _request_id.reset(token)
            exchange.record(scope, outcome)
