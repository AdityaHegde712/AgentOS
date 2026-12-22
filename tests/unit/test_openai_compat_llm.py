"""OpenAI-compatible adapter tests. All HTTP is mocked: no network calls."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from agentos.llm.openai_compat import OpenAICompatibleLLMAdapter, build_llm_adapter_from_env
from agentos.llm.simulated import SimulatedLLMAdapter


def _reply(content: str, usage: dict[str, Any] | None = None) -> httpx.Response:
    body: dict[str, Any] = {"choices": [{"message": {"content": content}}]}
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


def _adapter(response: httpx.Response, seen: list[httpx.Request] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return response

    return OpenAICompatibleLLMAdapter(
        base_url="https://llm.test/v1",
        api_key="test-key",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )


async def _plan(adapter: OpenAICompatibleLLMAdapter, history: list | None = None):
    return await adapter.plan_next_step("file_agent", {"path": "notes.txt"}, history or [])


async def test_tool_call_reply_parses_into_plan() -> None:
    seen: list[httpx.Request] = []
    content = '{"tool": "read_file", "args": {"path": "notes.txt"}, "done": false}'
    history = [{"step_no": 1, "action": "search_files", "result": {"matches": ["notes.txt"]}}]

    plan = await _plan(_adapter(_reply(content, {"cost": 0.004}), seen), history)

    assert (plan.tool, plan.args, plan.done) == ("read_file", {"path": "notes.txt"}, False)
    assert plan.cost_usd == 0.004
    request = seen[0]
    assert str(request.url) == "https://llm.test/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer test-key"
    sent = json.loads(request.content)
    assert sent["model"] == "test-model"
    assert "search_files" in sent["messages"][-1]["content"]


async def test_done_reply_parses_into_plan() -> None:
    plan = await _plan(_adapter(_reply('{"done": true, "final_answer": "Updated."}')))

    assert plan.done is True
    assert plan.final_answer == "Updated."
    assert plan.cost_usd == 0.0


async def test_fenced_json_reply_is_accepted() -> None:
    plan = await _plan(_adapter(_reply('```json\n{"done": true}\n```')))

    assert plan.done is True


@pytest.mark.parametrize(
    "content",
    [
        "Sure! I will read the file.",
        "[1, 2]",
        '{"done": false}',
        '{"tool": "rm_rf", "args": {}}',
        '{"tool": "read_file", "args": "notes.txt"}',
    ],
)
async def test_malformed_reply_raises_value_error(content: str) -> None:
    with pytest.raises(ValueError):
        await _plan(_adapter(_reply(content)))


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(429, text="rate limited"),
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json={"error": {"message": "upstream failed"}}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
    ],
)
async def test_bad_http_response_raises_value_error(response: httpx.Response) -> None:
    with pytest.raises(ValueError):
        await _plan(_adapter(response))


async def test_transport_failure_raises_value_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    adapter = OpenAICompatibleLLMAdapter(
        base_url="https://llm.test/v1",
        api_key="test-key",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ValueError):
        await _plan(adapter)


def test_env_defaults_to_simulated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)

    assert isinstance(build_llm_adapter_from_env(), SimulatedLLMAdapter)


@pytest.mark.parametrize(
    ("provider", "key_var", "base_url"),
    [
        ("openai", "OPENAI_API_KEY", "https://api.openai.com/v1"),
        ("openrouter", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),
    ],
)
def test_env_selects_provider(
    monkeypatch: pytest.MonkeyPatch, provider: str, key_var: str, base_url: str
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("LLM_MODEL", "some-model")
    monkeypatch.setenv(key_var, "test-key")

    adapter = build_llm_adapter_from_env()

    assert isinstance(adapter, OpenAICompatibleLLMAdapter)
    assert adapter.base_url == base_url
    assert adapter.model == "some-model"


@pytest.mark.parametrize(
    "env",
    [
        {"LLM_PROVIDER": "unknown"},
        {"LLM_PROVIDER": "openrouter", "LLM_MODEL": "m"},
        {"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "test-key"},
    ],
)
def test_incomplete_env_raises_value_error(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str]
) -> None:
    for name in ("LLM_PROVIDER", "LLM_MODEL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ValueError):
        build_llm_adapter_from_env()


async def test_persistent_httpx_client_reused_and_closed() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "tool": "read_file",
                                    "args": {"path": "a.py"},
                                    "done": False,
                                    "final_answer": None,
                                }
                            )
                        }
                    }
                ],
                "usage": {"cost": 0.0},
            },
        )

    adapter = OpenAICompatibleLLMAdapter(
        base_url="https://api.example.com/v1",
        api_key="test-key",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )
    await adapter.plan_next_step("file_agent", {"path": "a.py"}, [])
    first_client = adapter._client
    assert first_client is not None
    assert not first_client.is_closed

    await adapter.plan_next_step("file_agent", {"path": "a.py"}, [])
    assert adapter._client is first_client
    assert calls == 2

    await adapter.aclose()
    assert first_client.is_closed
    assert adapter._client is None
