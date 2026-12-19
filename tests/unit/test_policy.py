import pytest

from agentos.core.policy import PolicyDecision, evaluate_policy


def test_allows_safe_tool():
    assert evaluate_policy("read_ticket", {}, 0.0).decision is PolicyDecision.ALLOW


def test_blocks_unlisted_tool():
    r = evaluate_policy("delete_customer", {}, 0.0)
    assert r.decision is PolicyDecision.BLOCK


def test_refund_over_100_needs_approval():
    assert evaluate_policy("refund", {"amount": 150}, 0.0).decision is PolicyDecision.NEEDS_APPROVAL


@pytest.mark.parametrize("amount", [100, 50, 0])
def test_refund_at_or_under_100_allowed(amount):
    assert evaluate_policy("refund", {"amount": amount}, 0.0).decision is PolicyDecision.ALLOW


def test_refund_missing_amount_allowed():
    assert evaluate_policy("refund", {}, 0.0).decision is PolicyDecision.ALLOW


def test_refund_non_numeric_amount_blocked():
    assert evaluate_policy("refund", {"amount": "150"}, 0.0).decision is PolicyDecision.BLOCK


def test_budget_exhausted_blocks():
    assert evaluate_policy("read_ticket", {}, 1.0).decision is PolicyDecision.BLOCK
    r = evaluate_policy("read_ticket", {}, 0.5, max_cost_usd=0.5)
    assert r.decision is PolicyDecision.BLOCK


def test_budget_block_beats_approval():
    assert evaluate_policy("refund", {"amount": 500}, 2.0).decision is PolicyDecision.BLOCK
