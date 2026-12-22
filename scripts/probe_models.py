"""Probe OpenAI and OpenRouter endpoints for available models (never prints API keys)."""

from __future__ import annotations

import asyncio
import os
import sys

from dotenv import load_dotenv

from agentos.llm.openai_compat import PROVIDERS, OpenAICompatibleLLMAdapter


async def _probe_provider(provider: str, base_url: str, key_env: str) -> None:
    api_key = os.environ.get(key_env, "").strip()
    if not api_key:
        print(f"[{provider}] {key_env} not set in environment or .env — skipping")
        return

    adapter = OpenAICompatibleLLMAdapter(
        base_url=base_url,
        api_key=api_key,
        model="probe",
        timeout_s=20.0,
    )
    try:
        models = sorted(await adapter.list_models())
    except Exception as exc:
        print(f"[{provider}] FAILED to list models: {exc}")
        return

    print(f"[{provider}] OK — {len(models)} total models")
    if provider == "openrouter":
        free_models = [m for m in models if m.endswith(":free")]
        print(f"  :free models ({len(free_models)}):")
        for m in free_models[:25]:
            print(f"    - {m}")
    else:
        luna = [
            m
            for m in models
            if "luna" in m.lower() or "mini" in m.lower() or "nano" in m.lower()
        ]
        print(f"  luna / mini / nano candidates ({len(luna)}):")
        for m in luna[:25]:
            print(f"    - {m}")


async def main() -> int:
    load_dotenv()
    for provider, (base_url, key_env) in PROVIDERS.items():
        await _probe_provider(provider, base_url, key_env)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
