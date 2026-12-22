"""Runnable worker entrypoint: python -m agentos.workers.main."""

from __future__ import annotations

import asyncio
import os
import selectors
import sys
from pathlib import Path

import boto3
from redis.asyncio import Redis

from agentos.core.interfaces import ToolRegistry
from agentos.core.quotas import RedisTokenBucket
from agentos.db.repository import Repository
from agentos.llm.openai_compat import build_llm_adapter_from_env
from agentos.observability.logging import configure_logging, get_logger
from agentos.observability.metrics import start_metrics_server
from agentos.tools.filesystem import EditFileTool, ReadFileTool, SearchFilesTool
from agentos.workers.runner import SQSWorkerQueue, WorkerRunner

logger = get_logger("agentos.worker.main")


async def run_worker() -> None:
    configure_logging(level=os.environ.get("LOG_LEVEL", "INFO"))

    dsn = os.environ.get(
        "POSTGRES_DSN", "postgresql://agentos:agentos@localhost:5432/agentos"
    )
    sqs_endpoint = os.environ.get("SQS_ENDPOINT_URL", "http://localhost:9324")
    sqs_queue_url = os.environ.get(
        "SQS_QUEUE_URL", "http://localhost:9324/000000000000/agentos-runs"
    )
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    sandbox_dir = Path(os.environ.get("AGENTOS_SANDBOX_DIR", "./sandbox")).resolve()
    metrics_port = int(os.environ.get("WORKER_METRICS_PORT", "8001"))

    sandbox_dir.mkdir(parents=True, exist_ok=True)

    repo = await Repository.connect(dsn)
    await repo.init_schema()
    redis_client = Redis.from_url(redis_url)
    sqs_client = boto3.client(
        "sqs",
        endpoint_url=sqs_endpoint,
        region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
    )

    tools = ToolRegistry()
    tools.register(SearchFilesTool(root_dir=sandbox_dir))
    tools.register(ReadFileTool(root_dir=sandbox_dir))
    tools.register(EditFileTool(root_dir=sandbox_dir))

    llm = build_llm_adapter_from_env()
    runner = WorkerRunner(
        repo=repo,
        queue=SQSWorkerQueue(sqs_client, sqs_queue_url),
        llm=llm,
        tools=tools,
        quotas=RedisTokenBucket(redis_client, capacity=20, refill_per_second=20.0),
        worker_id=os.environ.get("WORKER_ID", "worker-1"),
    )

    start_metrics_server(metrics_port)
    logger.info(
        "worker_started",
        metrics_port=metrics_port,
        sandbox_dir=str(sandbox_dir),
        queue_url=sqs_queue_url,
    )

    try:
        await runner.run_forever()
    finally:
        if hasattr(llm, "aclose"):
            await llm.aclose()
        await redis_client.aclose()
        await repo.close()


def main() -> None:
    if sys.platform == "win32":
        asyncio.run(
            run_worker(),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    else:
        asyncio.run(run_worker())


if __name__ == "__main__":
    main()
