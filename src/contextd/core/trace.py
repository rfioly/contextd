"""Per-task / per-request trace ID contextvar helpers."""

from __future__ import annotations

import uuid
from contextvars import ContextVar

_trace_id_var: ContextVar[str | None] = ContextVar("contextd_trace_id", default=None)


def new_trace_id() -> str:
    """Generate a 32-char hex trace ID."""
    return uuid.uuid4().hex


def set_trace_id(trace_id: str) -> None:
    """Bind trace ID to current async context."""
    _trace_id_var.set(trace_id)


def get_trace_id() -> str | None:
    """Return current trace ID if set."""
    return _trace_id_var.get()


def ensure_trace_id() -> str:
    """Return existing trace ID or create and bind a new one."""
    current = _trace_id_var.get()
    if current is None:
        current = new_trace_id()
        _trace_id_var.set(current)
    return current


def clear_trace_id() -> None:
    """Clear trace ID from current async context."""
    _trace_id_var.set(None)
