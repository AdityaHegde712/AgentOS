"""Control-plane API tests using in-memory fakes (no Postgres/SQS needed)."""

import pytest
from fastapi.testclient import TestClient

from agentos.api.main import create_app


class FakeRepo:
    def __init__(self):
        self.runs: dict[str, dict] = {}

    async def init_schema(self):
        pass

    async def create_run(self, run_id, agent_name, input_payload):
        self.runs[run_id] = {
            "run_id": run_id,
            "agent_name": agent_name,
            "input_payload": input_payload,
            "status": "QUEUED",
            "steps": [],
        }
        return self.runs[run_id]

    async def get_run(self, run_id):
        return self.runs.get(run_id)

    async def update_run_status(self, run_id, expected_from, new_status):
        run = self.runs[run_id]
        if run["status"] != str(expected_from):
            return False
        run["status"] = str(new_status)
        return True


class FakeQueue:
    def __init__(self):
        self.sent: list[str] = []

    async def enqueue(self, run_id):
        self.sent.append(run_id)


@pytest.fixture
def ctx():
    repo, queue = FakeRepo(), FakeQueue()
    with TestClient(create_app(repo, queue)) as client:
        yield client, repo, queue


def test_post_runs_returns_202_and_enqueues(ctx):
    client, repo, queue = ctx
    resp = client.post("/runs", json={"agent": "refund_agent", "input": {"ticket_id": 881}})
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "QUEUED"
    assert queue.sent == [body["run_id"]]
    assert repo.runs[body["run_id"]]["input_payload"] == {"ticket_id": 881}


def test_get_run_404_then_found(ctx):
    client, _, _ = ctx
    assert client.get("/runs/nope").status_code == 404
    run_id = client.post("/runs", json={"agent": "a"}).json()["run_id"]
    got = client.get(f"/runs/{run_id}")
    assert got.status_code == 200
    assert got.json()["status"] == "QUEUED"


def test_cancel_transitions_to_failed_then_409(ctx):
    client, repo, _ = ctx
    run_id = client.post("/runs", json={"agent": "a"}).json()["run_id"]
    assert client.post(f"/runs/{run_id}/cancel").json()["status"] == "FAILED"
    assert repo.runs[run_id]["status"] == "FAILED"
    assert client.post(f"/runs/{run_id}/cancel").status_code == 409


def test_cancel_missing_run_404(ctx):
    client, _, _ = ctx
    assert client.post("/runs/nope/cancel").status_code == 404


def test_metrics_mounted(ctx):
    client, _, _ = ctx
    assert "agentos_active_workers" in client.get("/metrics").text
