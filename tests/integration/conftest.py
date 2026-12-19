"""Integration fixtures; skipped automatically when docker-compose services are down."""

import os
import socket
import uuid
from urllib.parse import urlparse

import boto3
import pytest

from agentos.db.repository import Repository
from agentos.queueing import RunQueue

DSN = os.environ.get("POSTGRES_DSN", "postgresql://agentos:agentos@localhost:5432/agentos")
SQS_ENDPOINT = os.environ.get("SQS_ENDPOINT_URL", "http://localhost:9324")


def _up(port: int) -> bool:
    try:
        socket.create_connection(("localhost", port), timeout=1).close()
        return True
    except OSError:
        return False


@pytest.fixture(scope="session", autouse=True)
def _require_services():
    pg_port = urlparse(DSN).port or 5432
    if not (_up(pg_port) and _up(9324)):
        pytest.skip("docker compose services (postgres, elasticmq) not running")


@pytest.fixture
async def repo():
    r = await Repository.connect(DSN)
    await r.init_schema()
    yield r
    await r.close()


@pytest.fixture
def sqs():
    client = boto3.client(
        "sqs",
        endpoint_url=SQS_ENDPOINT,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    url = client.create_queue(QueueName=f"test-{uuid.uuid4().hex[:8]}")["QueueUrl"]
    yield client, url
    client.delete_queue(QueueUrl=url)


@pytest.fixture
def queue(sqs):
    client, url = sqs
    return RunQueue(client, url)


@pytest.fixture
def drain():
    import json

    def _drain(sqs_pair) -> list[str]:
        client, url = sqs_pair
        out = []
        while True:
            msgs = client.receive_message(QueueUrl=url, MaxNumberOfMessages=10).get("Messages", [])
            if not msgs:
                return out
            for m in msgs:
                out.append(json.loads(m["Body"])["run_id"])
                client.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])

    return _drain
