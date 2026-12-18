"""Deterministic simulated LLM adapter for reproducible tests and benchmarks."""

from __future__ import annotations

from typing import Any

from agentos.core.interfaces import LLMPlan


class SimulatedLLMAdapter:
    """Deterministic planner supporting 'refund_agent' and 'mixed_workload_agent'."""

    def __init__(self, cost_per_call_usd: float = 0.002) -> None:
        self.cost_per_call_usd = cost_per_call_usd
        self.calls_made: int = 0

    async def plan_next_step(
        self,
        agent_name: str,
        input_payload: dict[str, Any],
        history: list[dict[str, Any]],
    ) -> LLMPlan:
        self.calls_made += 1
        completed_steps = len(history)

        if agent_name == "refund_agent":
            return self._plan_refund_agent(input_payload, completed_steps)
        if agent_name == "mixed_workload_agent":
            return self._plan_mixed_workload(input_payload, completed_steps)
        raise ValueError(f"Unsupported simulated agent: {agent_name}")

    def _plan_refund_agent(self, input_payload: dict[str, Any], completed_steps: int) -> LLMPlan:
        ticket_id = input_payload.get("ticket_id", 881)
        amount = input_payload.get("amount", 50)
        if completed_steps == 0:
            return LLMPlan(
                tool="read_ticket",
                args={"ticket_id": ticket_id, "amount": amount},
                cost_usd=self.cost_per_call_usd,
            )
        if completed_steps == 1:
            return LLMPlan(
                tool="refund",
                args={"ticket_id": ticket_id, "amount": amount},
                cost_usd=self.cost_per_call_usd,
            )
        if completed_steps == 2:
            return LLMPlan(
                tool="send_email",
                args={"ticket_id": ticket_id, "to": "customer@example.com"},
                cost_usd=self.cost_per_call_usd,
            )
        return LLMPlan(
            done=True,
            final_answer=f"Refund of ${amount} processed for ticket #{ticket_id}.",
            cost_usd=self.cost_per_call_usd,
        )

    def _plan_mixed_workload(self, input_payload: dict[str, Any], completed_steps: int) -> LLMPlan:
        total_steps = int(input_payload.get("num_steps", 2))
        if completed_steps < total_steps:
            return LLMPlan(
                tool="noop_step",
                args={"step": completed_steps + 1},
                cost_usd=self.cost_per_call_usd,
            )
        return LLMPlan(
            done=True,
            final_answer=f"Completed {total_steps} steps.",
            cost_usd=self.cost_per_call_usd,
        )
