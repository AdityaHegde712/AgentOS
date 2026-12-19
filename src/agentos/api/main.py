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
from agentos.observability.metrics import metrics_asgi_app
from agentos.queueing import RunQueue

TERMINAL = {RunStatus.COMPLETED.value, RunStatus.FAILED.value}


class CreateRunRequest(BaseModel):
    agent: str
    input: dict[str, Any] = {}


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

    return app


app = create_app()
