"""Deterministic dry-run order construction; this module never submits an Alpaca order."""

from __future__ import annotations

import hashlib
from decimal import ROUND_DOWN, Decimal
from typing import Literal
from uuid import UUID

from ..config import Settings
from ..domain import ExecutionPlan, OrderIntent
from ..errors import OrderSubmissionDisabled, SafetyViolation


class AlpacaDryRunAdapter:
    """Build auditable Alpaca-compatible order intents without network submission."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def client_order_id(plan_id: UUID, symbol: str) -> str:
        """Return one idempotency key for one plan/symbol pair.

        Quantity and side are intentionally excluded: a retry must not acquire a
        new identity merely because a price snapshot changed. A changed intent
        under the same plan is a conflict, not a second order.
        """
        seed = f"{plan_id}:{symbol}".encode()
        return f"dry-{hashlib.sha256(seed).hexdigest()[:40]}"

    def build_intents(
        self,
        plan: ExecutionPlan,
        prices: dict[str, Decimal],
        current_quantities: dict[str, Decimal],
        account_equity: Decimal,
    ) -> list[OrderIntent]:
        """Create deterministic target-delta intents. No request is sent to any broker."""
        if plan.status != "approved":
            raise SafetyViolation("blocked plans cannot produce dry-run order intents")
        if account_equity <= 0:
            raise ValueError("account_equity must be positive and explicitly supplied")
        current = current_quantities
        intents: list[OrderIntent] = []
        for symbol, weight in sorted(plan.target_weights.items()):
            price = prices.get(symbol)
            if price is None or price <= 0:
                raise ValueError(f"missing valid price for {symbol}")
            target_quantity = (account_equity * weight / price).quantize(Decimal("1"), rounding=ROUND_DOWN)
            delta = target_quantity - current.get(symbol, Decimal("0"))
            if delta == 0:
                continue
            side: Literal["buy", "sell"] = "buy" if delta > 0 else "sell"
            quantity = abs(delta)
            client_id = self.client_order_id(plan.plan_id, symbol)
            intents.append(
                OrderIntent(
                    plan_id=plan.plan_id,
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    client_order_id=client_id,
                    reason_codes=("dry_run", "target_rebalance", "paper_only"),
                )
            )
        return intents

    def submit_order(self, _: OrderIntent) -> None:
        """Fail closed even if a caller explicitly tries to submit an intent."""
        raise OrderSubmissionDisabled("V1.1 dry-run adapter cannot submit broker orders")
