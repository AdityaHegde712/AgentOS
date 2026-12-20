"""Runnable FastAPI control plane entrypoint: python -m agentos.api.serve.

Uses SelectorEventLoop on Windows so psycopg async connection pools work reliably.
"""

from __future__ import annotations

import asyncio
import os
import selectors
import sys

import uvicorn


def main() -> None:
    host = os.environ.get("API_HOST", "0.0.0.0")
    port = int(os.environ.get("API_PORT", "8000"))

    config = uvicorn.Config("agentos.api.main:app", host=host, port=port, log_level="info")
    server = uvicorn.Server(config)

    if sys.platform == "win32":
        asyncio.run(
            server.serve(),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    else:
        asyncio.run(server.serve())


if __name__ == "__main__":
    main()
