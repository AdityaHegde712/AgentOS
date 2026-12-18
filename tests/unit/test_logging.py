"""Unit tests for structured JSON logging."""

import io
import json

from agentos.observability.logging import (
    bind_run_context,
    clear_run_context,
    configure_logging,
    get_logger,
)


def test_structured_json_logging_includes_bound_context() -> None:
    buf = io.StringIO()
    clear_run_context()
    configure_logging(level="INFO", stream=buf)

    bind_run_context(run_id="run42", step_no=2, worker_id="worker-1", trace_id="tr-9")
    logger = get_logger("agentos.test")
    logger.info("step_started", tool="refund")
    clear_run_context()

    lines = [line for line in buf.getvalue().strip().splitlines() if line]
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["event"] == "step_started"
    assert payload["level"] == "info"
    assert payload["run_id"] == "run42"
    assert payload["step_no"] == 2
    assert payload["worker_id"] == "worker-1"
    assert payload["trace_id"] == "tr-9"
    assert payload["tool"] == "refund"
    assert "timestamp" in payload
