"""Connectivity probe for the configured LLM provider.

Reads LLM_PROVIDER, LLM_MODEL and the provider's API key from the environment.
Usage: python scripts/check_llm.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import time

from agentos.llm.openai_compat import OpenAICompatibleLLMAdapter, build_llm_adapter_from_env

PROMPT = 'Reply with JSON: {"ok": true}'


async def probe(adapter: OpenAICompatibleLLMAdapter) -> None:
    models = await adapter.list_models()
    listed = "yes" if adapter.model in models else "no"
    print(f"Model: {adapter.model} (listed by provider: {listed}, {len(models)} models)")

    started = time.monotonic()
    reply, _ = await adapter.complete([{"role": "user", "content": PROMPT}])
    latency_ms = int((time.monotonic() - started) * 1000)
    print(f"Reply: {reply.strip()[:100]}")
    print(f"PASS in {latency_ms} ms")


def main() -> int:
    try:
        adapter = build_llm_adapter_from_env()
        if not isinstance(adapter, OpenAICompatibleLLMAdapter):
            print("FAIL: set LLM_PROVIDER to openai or openrouter (it is simulated or unset)")
            return 1
        print(f"Provider: {os.environ['LLM_PROVIDER']}")
        asyncio.run(probe(adapter))
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
