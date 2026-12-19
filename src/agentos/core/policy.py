"""Policy-as-code interceptor (W4): runs between LLM plan and tool call."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

ALLOWED_TOOLS: frozenset[str] = frozenset(
    {"read_ticket", "refund", "send_email", "search_files", "read_file", "edit_file"}
)
REFUND_APPROVAL_THRESHOLD_USD = 100
MAX_COST_USD = 1.0


class PolicyDecision(Enum):
    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    NEEDS_APPROVAL = "NEEDS_APPROVAL"


@dataclass(frozen=True)
class PolicyResult:
    decision: PolicyDecision
    reason: str


def evaluate_policy(
    tool_name: str,
    args: dict,
    run_cost_usd: float,
    max_cost_usd: float = MAX_COST_USD,
) -> PolicyResult:
    """Decide whether a planned tool call may run.

    Hard blocks (unknown tool, budget exhausted) are checked before approval so an
    over-budget refund is rejected rather than parked for a human.
    """
    if tool_name not in ALLOWED_TOOLS:
        return PolicyResult(PolicyDecision.BLOCK, f"tool '{tool_name}' is not allowed")
    if run_cost_usd >= max_cost_usd:
        return PolicyResult(
            PolicyDecision.BLOCK,
            f"run cost {run_cost_usd} reached budget {max_cost_usd}",
        )
    if tool_name == "refund":
        amount = args.get("amount", 0)
        if not isinstance(amount, (int, float)) or isinstance(amount, bool):
            return PolicyResult(PolicyDecision.BLOCK, "refund amount must be a number")
        if amount > REFUND_APPROVAL_THRESHOLD_USD:
            return PolicyResult(
                PolicyDecision.NEEDS_APPROVAL,
                f"refund {amount} exceeds {REFUND_APPROVAL_THRESHOLD_USD}",
            )
    return PolicyResult(PolicyDecision.ALLOW, "ok")
