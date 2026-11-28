"""Request trace_id contextvar and pipeline step timing helper."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import structlog

_trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")


def get_trace_id() -> str:
    """Return the current request trace_id, or generate a fallback."""
    return _trace_id_var.get() or str(uuid.uuid4())


def set_trace_id(trace_id: str) -> None:
    """Bind trace_id into both ContextVar and structlog contextvars."""
    _trace_id_var.set(trace_id)
    structlog.contextvars.bind_contextvars(trace_id=trace_id)


def clear_trace_context() -> None:
    """Clear structlog contextvars at the end of a request."""
    _trace_id_var.set("")
    structlog.contextvars.clear_contextvars()


@dataclass
class StepRecord:
    """Captured metadata for one pipeline step."""

    name: str
    status: str = "OK"
    ms: int = 0
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize step record for persistence in pipeline_run.steps."""
        return {
            "name": self.name,
            "status": self.status,
            "ms": self.ms,
            "summary": self.summary,
        }


@contextmanager
def step(name: str, steps_log: list[dict[str, Any]] | None = None) -> Iterator[StepRecord]:
    """Measure a pipeline step's duration and record its status and summary.

    Args:
        name: Fixed step name (e.g. 'normalize', 'intent_agent').
        steps_log: Optional list to append the serialized step record to.

    Yields:
        StepRecord whose summary/status can be mutated inside the block.
    """
    rec = StepRecord(name=name)
    start = time.perf_counter()
    try:
        yield rec
    except Exception as exc:
        rec.status = "ERROR"
        rec.summary.setdefault("error", type(exc).__name__)
        raise
    finally:
        rec.ms = max(0, int((time.perf_counter() - start) * 1000))
        if steps_log is not None:
            steps_log.append(rec.to_dict())
