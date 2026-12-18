"""Unit tests for ToolRegistry, Refund tools, and SimulatedLLMAdapter."""

import pytest

from agentos.core.interfaces import ToolNotFoundError, ToolRegistry
from agentos.llm.simulated import SimulatedLLMAdapter
from agentos.testing.fault_injection import LostReplyError, LostReplyInjector
from agentos.tools.refund import MockPaymentsLedger, ReadTicketTool, RefundTool


def test_tool_registry_register_and_lookup() -> None:
    registry = ToolRegistry()
    tool = ReadTicketTool()
    registry.register(tool)

    assert registry.get("read_ticket") is tool
    assert registry.list_names() == ["read_ticket"]
    with pytest.raises(ToolNotFoundError):
        registry.get("missing_tool")


async def test_refund_tool_idempotency_prevents_duplicate_charge_on_lost_reply() -> None:
    ledger = MockPaymentsLedger()
    injector = LostReplyInjector(failure_rate=1.0, seed=1)
    tool = RefundTool(ledger=ledger, enforce_idempotency=True, injector=injector)

    with pytest.raises(LostReplyError):
        await tool.execute({"amount": 50}, idempotency_key="run42-step2")

    # Retry with same idempotency key after reply loss (using clean injector)
    retry_tool = RefundTool(ledger=ledger, enforce_idempotency=True)
    receipt = await retry_tool.execute({"amount": 50}, idempotency_key="run42-step2")

    assert receipt["receipt_id"] == "R-1"
    assert ledger.actual_refunds == 1
    assert ledger.charge_attempts == 2


async def test_simulated_llm_adapter_refund_plan_sequence() -> None:
    llm = SimulatedLLMAdapter()
    p1 = await llm.plan_next_step("refund_agent", {"ticket_id": 881, "amount": 50}, [])
    p2 = await llm.plan_next_step("refund_agent", {"ticket_id": 881, "amount": 50}, [{}])
    p3 = await llm.plan_next_step("refund_agent", {"ticket_id": 881, "amount": 50}, [{}, {}])
    p4 = await llm.plan_next_step("refund_agent", {"ticket_id": 881, "amount": 50}, [{}, {}, {}])

    assert p1.tool == "read_ticket"
    assert p2.tool == "refund"
    assert p3.tool == "send_email"
    assert p4.done is True
