"""Unit tests for ToolRegistry, sandboxed filesystem tools, and SimulatedLLMAdapter."""

from pathlib import Path

import pytest

from agentos.core.interfaces import ToolNotFoundError, ToolRegistry
from agentos.llm.simulated import SimulatedLLMAdapter
from agentos.testing.fault_injection import LostReplyError, LostReplyInjector
from agentos.tools.filesystem import EditFileTool, ReadFileTool, SearchFilesTool


def test_tool_registry_register_and_lookup(tmp_path: Path) -> None:
    registry = ToolRegistry()
    tool = SearchFilesTool(root_dir=tmp_path)
    registry.register(tool)

    assert registry.get("search_files") is tool
    assert registry.list_names() == ["search_files"]
    with pytest.raises(ToolNotFoundError):
        registry.get("missing_tool")


async def test_filesystem_search_and_read(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("alpha TODO beta", encoding="utf-8")

    search_tool = SearchFilesTool(root_dir=tmp_path)
    read_tool = ReadFileTool(root_dir=tmp_path)

    search_res = await search_tool.execute({"query": "TODO"}, idempotency_key="r1-step1")
    read_res = await read_tool.execute({"path": "notes.txt"}, idempotency_key="r1-step2")

    assert search_res["matches"] == ["notes.txt"]
    assert read_res["content"] == "alpha TODO beta"


async def test_edit_file_idempotency_prevents_duplicate_edit_on_lost_reply(tmp_path: Path) -> None:
    target = tmp_path / "counter.txt"
    target.write_text("count=0", encoding="utf-8")

    injector = LostReplyInjector(failure_rate=1.0, seed=1)
    failing_edit = EditFileTool(root_dir=tmp_path, enforce_idempotency=True, injector=injector)

    with pytest.raises(LostReplyError):
        await failing_edit.execute(
            {"path": "counter.txt", "find": "count=0", "replace": "count=1"},
            idempotency_key="r1-step3",
        )

    # Retry using the same tool instance/applied_keys after reply loss (clean injector)
    failing_edit._injector = failing_edit._injector.__class__(failure_rate=0.0)
    res = await failing_edit.execute(
        {"path": "counter.txt", "find": "count=0", "replace": "count=1"},
        idempotency_key="r1-step3",
    )

    assert res["path"] == "counter.txt"
    assert failing_edit.edit_count == 1
    assert target.read_text(encoding="utf-8") == "count=1"


async def test_edit_file_blocks_sandbox_escape(tmp_path: Path) -> None:
    tool = EditFileTool(root_dir=tmp_path)
    with pytest.raises(ValueError, match="escapes sandbox root"):
        await tool.execute({"path": "../outside.txt", "replace": "x"}, idempotency_key="r1-step1")


async def test_simulated_llm_adapter_file_agent_sequence() -> None:
    llm = SimulatedLLMAdapter()
    payload = {"path": "notes.txt", "query": "TODO", "find": "TODO", "replace": "DONE"}

    p1 = await llm.plan_next_step("file_agent", payload, [])
    p2 = await llm.plan_next_step("file_agent", payload, [{}])
    p3 = await llm.plan_next_step("file_agent", payload, [{}, {}])
    p4 = await llm.plan_next_step("file_agent", payload, [{}, {}, {}])

    assert p1.tool == "search_files"
    assert p2.tool == "read_file"
    assert p3.tool == "edit_file"
    assert p4.done is True
