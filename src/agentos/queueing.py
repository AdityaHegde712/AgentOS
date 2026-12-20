"""Minimal async wrapper over boto3 SQS (ElasticMQ locally, AWS SQS in cloud)."""

from __future__ import annotations

import asyncio
import json
import os

import boto3


class RunQueue:
    def __init__(self, client, queue_url: str) -> None:
        self._client = client
        self._queue_url = queue_url

    @classmethod
    def from_env(cls) -> RunQueue:
        client = boto3.client(
            "sqs",
            endpoint_url=os.environ.get("SQS_ENDPOINT_URL"),
            region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
        )
        url = os.environ.get(
            "SQS_QUEUE_URL", "http://localhost:9324/000000000000/agentos-runs"
        )
        return cls(client, url)

    async def enqueue(self, run_id: str) -> None:
        await asyncio.to_thread(
            self._client.send_message,
            QueueUrl=self._queue_url,
            MessageBody=json.dumps({"run_id": run_id}),
        )
