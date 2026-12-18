"""Structured JSON logging with run/step/worker/trace context binding."""

from __future__ import annotations

import logging
import sys
from typing import Any, TextIO

import structlog


def configure_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    """Configure structlog and stdlib logging to emit single-line JSON logs."""
    log_level = getattr(logging, level.upper(), logging.INFO)
    target_stream = stream or sys.stdout

    logging.basicConfig(
        format="%(message)s",
        stream=target_stream,
        level=log_level,
        force=True,
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str = "agentos") -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)


def bind_run_context(
    *,
    run_id: str | None = None,
    step_no: int | None = None,
    worker_id: str | None = None,
    trace_id: str | None = None,
    **extra: Any,
) -> None:
    """Bind execution identifiers into async-safe contextvars for current task."""
    ctx: dict[str, Any] = {
        k: v
        for k, v in {
            "run_id": run_id,
            "step_no": step_no,
            "worker_id": worker_id,
            "trace_id": trace_id,
            **extra,
        }.items()
        if v is not None
    }
    if ctx:
        structlog.contextvars.bind_contextvars(**ctx)


def clear_run_context() -> None:
    """Clear all bound contextvars for the current task."""
    structlog.contextvars.clear_contextvars()
