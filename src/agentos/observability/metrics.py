"""Prometheus metrics shared by the API and worker processes."""

from __future__ import annotations

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    make_asgi_app,
    start_http_server,
)

REGISTRY = CollectorRegistry(auto_describe=True)

STEP_DURATION_SECONDS = Histogram(
    "agentos_step_duration_seconds",
    "Step execution duration",
    ["tool", "status"],
    registry=REGISTRY,
)
STEP_RETRIES_TOTAL = Counter(
    "agentos_step_retries_total",
    "Total step retries",
    ["tool", "reason"],
    registry=REGISTRY,
)
ACTIVE_WORKERS = Gauge(
    "agentos_active_workers",
    "Active worker tasks",
    registry=REGISTRY,
)
DUPLICATE_SIDE_EFFECTS_TOTAL = Counter(
    "agentos_duplicate_side_effects_total",
    "Detected duplicate side effects",
    ["tool"],
    registry=REGISTRY,
)


def start_metrics_server(port: int) -> None:
    """Serve ``/metrics`` on ``port`` in a background thread (for worker processes)."""
    start_http_server(port, registry=REGISTRY)


def metrics_asgi_app():
    """Return an ASGI app exposing ``/metrics``; mount it in FastAPI with ``app.mount``."""
    return make_asgi_app(registry=REGISTRY)
