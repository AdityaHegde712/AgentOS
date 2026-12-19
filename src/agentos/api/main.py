"""FastAPI control plane."""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel

from agentos.core.state_machine import RunStatus
from agentos.db.repository import Repository
from agentos.db.trajectory import append_trajectory
from agentos.observability.metrics import metrics_asgi_app
from agentos.queueing import RunQueue

TERMINAL = {RunStatus.COMPLETED.value, RunStatus.FAILED.value}


class CreateRunRequest(BaseModel):
    agent: str
    input: dict[str, Any] = {}


class ApprovalRequest(BaseModel):
    approver: str | None = None
    reason: str | None = None


def get_repo(request: Request) -> Repository:
    return request.app.state.repo


def get_queue(request: Request) -> RunQueue:
    return request.app.state.queue


RepoDep = Annotated[Repository, Depends(get_repo)]
QueueDep = Annotated[RunQueue, Depends(get_queue)]


def create_app(repo: Repository | None = None, queue: RunQueue | None = None) -> FastAPI:
    """Build the app. Pass ``repo``/``queue`` in tests; otherwise they come from env."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owns_repo = repo is None
        app.state.repo = repo or await Repository.connect(
            os.environ.get("POSTGRES_DSN", "postgresql://agentos:agentos@localhost:5432/agentos")
        )
        await app.state.repo.init_schema()
        app.state.queue = queue or RunQueue.from_env()
        try:
            yield
        finally:
            if owns_repo:
                await app.state.repo.close()

    app = FastAPI(title="AgentOS Control Plane", lifespan=lifespan)
    app.mount("/metrics", metrics_asgi_app())

    @app.post("/runs", status_code=202)
    async def post_run(
        body: CreateRunRequest,
        repo: RepoDep,
        queue: QueueDep,
    ):
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        await repo.create_run(run_id, body.agent, body.input)
        # If we crash between the insert and this send, the sweeper recovers the run.
        await queue.enqueue(run_id)
        return {"run_id": run_id, "status": RunStatus.QUEUED.value}

    @app.get("/runs/{run_id}")
    async def get_run(run_id: str, repo: RepoDep):
        run = await repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, f"run {run_id} not found")
        return run

    @app.post("/runs/{run_id}/cancel")
    async def cancel_run(run_id: str, repo: RepoDep):
        for _ in range(3):  # retry if a worker changes status between read and update
            run = await repo.get_run(run_id)
            if run is None:
                raise HTTPException(404, f"run {run_id} not found")
            if run["status"] in TERMINAL:
                raise HTTPException(409, f"run already {run['status']}")
            if await repo.update_run_status(run_id, run["status"], RunStatus.FAILED):
                return {"run_id": run_id, "status": RunStatus.FAILED.value}
        raise HTTPException(409, "run state changed concurrently; retry")

    async def _resolve_approval(
        run_id: str,
        decision: str,
        new_status: RunStatus,
        body: ApprovalRequest | None,
        repo: Repository,
    ) -> None:
        run = await repo.get_run(run_id)
        if run is None:
            raise HTTPException(404, f"run {run_id} not found")
        # Atomic compare-and-set: concurrent approve/reject/cancel can only win once.
        if not await repo.update_run_status(run_id, RunStatus.WAITING_APPROVAL, new_status):
            raise HTTPException(409, f"run is not WAITING_APPROVAL (was {run['status']})")
        payload = {"decision": decision, **(body.model_dump(exclude_none=True) if body else {})}
        step_no = await repo.latest_step_no(run_id)
        await append_trajectory(repo, run_id, step_no, "APPROVAL", payload)

    @app.post("/runs/{run_id}/approve")
    async def approve_run(
        run_id: str,
        repo: RepoDep,
        queue: QueueDep,
        body: ApprovalRequest | None = None,
    ):
        await _resolve_approval(run_id, "approved", RunStatus.QUEUED, body, repo)
        # A crash before this send leaves a stale QUEUED row; the sweeper re-enqueues it.
        await queue.enqueue(run_id)
        return {"run_id": run_id, "status": RunStatus.QUEUED.value}

    @app.post("/runs/{run_id}/reject")
    async def reject_run(run_id: str, repo: RepoDep, body: ApprovalRequest | None = None):
        await _resolve_approval(run_id, "rejected", RunStatus.FAILED, body, repo)
        return {"run_id": run_id, "status": RunStatus.FAILED.value}

    @app.get("/runs/{run_id}/trajectory")
    async def get_trajectory(run_id: str, repo: RepoDep):
        if await repo.get_run(run_id) is None:
            raise HTTPException(404, f"run {run_id} not found")
        return await repo.get_trajectory(run_id)

    return app


app = create_app()
