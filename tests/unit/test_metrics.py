from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import generate_latest

from agentos.observability import metrics


def test_metrics_registered_with_expected_names():
    names = {m.name for m in metrics.REGISTRY.collect()}
    assert {
        "agentos_step_duration_seconds",
        "agentos_step_retries",
        "agentos_active_workers",
        "agentos_duplicate_side_effects",
    } <= names


def test_metrics_text_output_reflects_updates():
    metrics.STEP_DURATION_SECONDS.labels(tool="refund", status="ok").observe(0.25)
    metrics.STEP_RETRIES_TOTAL.labels(tool="refund", reason="timeout").inc()
    metrics.DUPLICATE_SIDE_EFFECTS_TOTAL.labels(tool="refund").inc()
    metrics.ACTIVE_WORKERS.set(3)

    text = generate_latest(metrics.REGISTRY).decode()

    assert 'agentos_step_duration_seconds_count{status="ok",tool="refund"} 1.0' in text
    assert 'agentos_step_retries_total{reason="timeout",tool="refund"}' in text
    assert 'agentos_duplicate_side_effects_total{tool="refund"}' in text
    assert "agentos_active_workers 3.0" in text


def test_metrics_endpoint_mounts_in_fastapi():
    app = FastAPI()
    app.mount("/metrics", metrics.metrics_asgi_app())
    resp = TestClient(app).get("/metrics")
    assert resp.status_code == 200
    assert "agentos_active_workers" in resp.text
