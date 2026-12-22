"""Observe provider attempts without retaining input, output or custom model names."""

import asyncio
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

import httpx

from app.core.http_metrics import current_request_id

logger = logging.getLogger("uvicorn.error.lockoffer.model")
_COUNTERS = ("prompt_tokens", "completion_tokens", "total_tokens")


@dataclass
class ModelAttempt:
    operation: str
    model: str
    status: int | None = None
    started: float = field(default_factory=perf_counter)
    first_text_ms: float | None = None
    usage: dict[str, int] = field(default_factory=dict)
    request_id: str | None = field(default_factory=current_request_id)

    def elapsed(self) -> float:
        return round((perf_counter() - self.started) * 1000, 2)

    def observe_usage(self, usage: Any) -> None:
        if not isinstance(usage, dict):
            return
        for key in _COUNTERS:
            value = usage.get(key)
            if type(value) is int and 0 <= value < 2**63:
                self.usage[key] = value

    def record(self, outcome: str) -> None:
        event = {
            "event": "model.attempt",
            "request_id": self.request_id,
            "model": self.model,
            "operation": self.operation,
            "outcome": outcome,
            "status": self.status,
            "duration_ms": self.elapsed(),
            "first_text_ms": self.first_text_ms,
            **{key: self.usage.get(key) for key in _COUNTERS},
        }
        logger.info(json.dumps(event, separators=(",", ":")), extra={"model": event})


@contextmanager
def measure_attempt(operation: str, model: str) -> Iterator[ModelAttempt]:
    attempt = ModelAttempt(operation, model)
    outcome = "error"
    try:
        yield attempt
        outcome = "completed"
    except (GeneratorExit, asyncio.CancelledError):
        outcome = "cancelled"
        raise
    except (TimeoutError, httpx.TimeoutException):
        outcome = "timeout"
        raise
    except httpx.HTTPStatusError:
        outcome = "http_error"
        raise
    except httpx.TransportError:
        outcome = "transport_error"
        raise
    except ValueError:
        outcome = "invalid_response"
        raise
    finally:
        attempt.record(outcome)
