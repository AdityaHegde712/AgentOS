import uuid

from conftest import DSN
from fastapi.testclient import TestClient

from agentos.api.main import create_app
from agentos.workers.sweeper import sweep_once


def test_post_get_flow(queue, sqs, drain, monkeypatch):
    monkeypatch.setenv("POSTGRES_DSN", DSN)
    with TestClient(create_app(None, queue)) as client:
        resp = client.post("/runs", json={"agent": "refund_agent", "input": {"ticket_id": 881}})
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]
        got = client.get(f"/runs/{run_id}")
        assert got.status_code == 200
        assert got.json()["status"] == "QUEUED"
        assert got.json()["steps"] == []
    assert run_id in drain(sqs)


async def test_update_run_status_is_atomic(repo):
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    await repo.create_run(run_id, "a", {})
    assert await repo.update_run_status(run_id, "QUEUED", "RUNNING") is True
    assert await repo.update_run_status(run_id, "QUEUED", "RUNNING") is False


async def test_step_lifecycle(repo):
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    await repo.create_run(run_id, "a", {})
    await repo.upsert_step_plan(run_id, 1, "read_ticket", {"tool": "read_ticket"})
    await repo.mark_step_in_progress(run_id, 1, f"{run_id}-step1")
    await repo.mark_step_in_progress(run_id, 1, f"{run_id}-step1")  # retry re-entry
    await repo.mark_step_completed(run_id, 1, {"ok": True})
    # replan after completion must not clobber the finished step
    await repo.upsert_step_plan(run_id, 1, "other", {"tool": "other"})
    (step,) = (await repo.get_run(run_id))["steps"]
    assert step["status"] == "COMPLETED"
    assert step["action"] == "read_ticket"
    assert step["attempt_count"] == 2


async def test_sweeper_reenqueues_stale_queued_only(repo, queue, sqs, drain):
    stale = f"run-{uuid.uuid4().hex[:8]}"
    fresh = f"run-{uuid.uuid4().hex[:8]}"
    done = f"run-{uuid.uuid4().hex[:8]}"
    for rid in (stale, fresh, done):
        await repo.create_run(rid, "a", {})
    await repo.update_run_status(done, "QUEUED", "RUNNING")
    async with repo._pool.connection() as conn:
        await conn.execute(
            "UPDATE runs SET updated_at = now() - interval '5 minutes' WHERE run_id IN (%s, %s)",
            (stale, done),
        )
    swept = await sweep_once(repo, queue, older_than_seconds=120)
    assert stale in swept and fresh not in swept and done not in swept
    assert stale in drain(sqs)
    # touched, so a second sweep does not re-enqueue it
    assert stale not in await sweep_once(repo, queue, older_than_seconds=120)
