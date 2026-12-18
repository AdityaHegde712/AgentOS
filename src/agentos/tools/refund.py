"""Simulated Refund Agent tools with idempotency ledger and fault injection hooks."""

from __future__ import annotations

from typing import Any

from agentos.testing.fault_injection import FaultInjector, NoOpFaultInjector


class MockPaymentsLedger:
    """Simulates a downstream payment provider's idempotency-key store."""

    def __init__(self) -> None:
        self.processed_keys: dict[str, dict[str, Any]] = {}
        self.charge_attempts: int = 0
        self.actual_refunds: int = 0


class ReadTicketTool:
    """Safe, read-only tool that fetches ticket details."""

    name = "read_ticket"
    is_side_effect = False

    def __init__(self, injector: FaultInjector | None = None) -> None:
        self._injector = injector or NoOpFaultInjector()

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._injector.maybe_fail_before(self.name)
        ticket_id = args.get("ticket_id", 0)
        amount = args.get("amount", 50)
        result = {
            "ticket_id": ticket_id,
            "summary": f"Customer requests ${amount} refund",
            "amount": amount,
        }
        self._injector.maybe_fail_after(self.name)
        return result


class RefundTool:
    """Side-effecting refund tool backed by MockPaymentsLedger."""

    name = "refund"
    is_side_effect = True

    def __init__(
        self,
        ledger: MockPaymentsLedger | None = None,
        *,
        enforce_idempotency: bool = True,
        injector: FaultInjector | None = None,
    ) -> None:
        self.ledger = ledger or MockPaymentsLedger()
        self.enforce_idempotency = enforce_idempotency
        self._injector = injector or NoOpFaultInjector()

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._injector.maybe_fail_before(self.name)
        self.ledger.charge_attempts += 1

        if self.enforce_idempotency and idempotency_key in self.ledger.processed_keys:
            cached = self.ledger.processed_keys[idempotency_key]
            self._injector.maybe_fail_after(self.name)
            return cached

        amount = args.get("amount", 0)
        receipt = {
            "receipt_id": f"R-{self.ledger.actual_refunds + 1}",
            "amount": amount,
            "idempotency_key": idempotency_key,
        }
        self.ledger.actual_refunds += 1
        if self.enforce_idempotency:
            self.ledger.processed_keys[idempotency_key] = receipt

        self._injector.maybe_fail_after(self.name)
        return receipt


class SendEmailTool:
    """Side-effecting notification tool."""

    name = "send_email"
    is_side_effect = True

    def __init__(self, injector: FaultInjector | None = None) -> None:
        self._injector = injector or NoOpFaultInjector()
        self.sent_keys: dict[str, dict[str, Any]] = {}

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._injector.maybe_fail_before(self.name)
        if idempotency_key in self.sent_keys:
            cached = self.sent_keys[idempotency_key]
            self._injector.maybe_fail_after(self.name)
            return cached

        result = {"sent": True, "to": args.get("to", "customer@example.com")}
        self.sent_keys[idempotency_key] = result
        self._injector.maybe_fail_after(self.name)
        return result
