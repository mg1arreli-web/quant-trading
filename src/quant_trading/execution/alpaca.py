"""Deterministic dry-run construction; this module never submits an Alpaca order."""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal
from typing import Literal
from uuid import UUID

from ..config import Settings
from ..domain import (
    ApprovalRecord,
    OrderIntent,
    PortfolioSnapshot,
    ProposedTrade,
    ResearchPlan,
    deterministic_client_order_id,
    proposed_trade_digest,
)
from ..errors import DataValidationError, OrderSubmissionDisabled, SafetyViolation
from ..risk.gate import evaluate_approval


def propose_trades(plan: ResearchPlan, snapshot: PortfolioSnapshot) -> tuple[ProposedTrade, ...]:
    """Create whole-share target deltas across every current and target symbol."""
    weights = plan.weight_map()
    positions = snapshot.position_map()
    symbols = sorted(set(weights).union(positions))
    missing_prices = sorted(set(plan.data_artifact.expected_symbols).difference(positions))
    if missing_prices:
        raise DataValidationError(f"portfolio snapshot is missing expected-universe entries: {missing_prices}")
    trades: list[ProposedTrade] = []
    for symbol in symbols:
        position = positions[symbol]
        target_weight = weights.get(symbol, Decimal("0"))
        target_quantity = (snapshot.account_equity * target_weight / position.reference_price).quantize(
            Decimal("1"), rounding=ROUND_DOWN
        )
        trades.append(
            ProposedTrade(
                symbol=symbol,
                target_weight=target_weight,
                reference_price=position.reference_price,
                previous_quantity=position.quantity,
                target_quantity=target_quantity,
                delta_quantity=target_quantity - position.quantity,
            )
        )
    return tuple(trades)


class AlpacaDryRunAdapter:
    """Build auditable Alpaca-compatible intents without network submission."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def client_order_id(approval_id: UUID, symbol: str) -> str:
        return deterministic_client_order_id(approval_id, symbol)

    def verify_approval(
        self,
        plan: ResearchPlan,
        snapshot: PortfolioSnapshot,
        approval: ApprovalRecord,
    ) -> tuple[ProposedTrade, ...]:
        if plan.plan_id != plan.expected_id():
            raise SafetyViolation("research plan identity does not match its canonical payload")
        if approval.approval_id != approval.expected_id():
            raise SafetyViolation("approval identity does not match its canonical payload")
        if approval.plan_id != plan.plan_id:
            raise SafetyViolation("approval does not reference the supplied research plan")
        if approval.portfolio_snapshot_id != snapshot.fingerprint():
            raise SafetyViolation("approval does not reference the supplied portfolio snapshot")
        if approval.policy_version != self.settings.risk_policy_version:
            raise SafetyViolation("approval risk-policy version does not match active settings")
        if approval.config_hash != self.settings.fingerprint():
            raise SafetyViolation("approval configuration does not match active settings")
        trades = propose_trades(plan, snapshot)
        digest = proposed_trade_digest(trades)
        allowed, events, turnover = evaluate_approval(
            plan,
            snapshot,
            trades,
            self.settings,
            bootstrap=approval.bootstrap,
            created_at=approval.created_at,
        )
        if digest != approval.proposed_trade_digest:
            raise SafetyViolation("approval proposed-trade digest does not match reconstructed trades")
        if turnover != approval.turnover or events != approval.events or allowed != approval.allowed:
            raise SafetyViolation("approval risk decision does not match reconstructed evidence")
        return trades

    def build_intents(
        self,
        plan: ResearchPlan,
        snapshot: PortfolioSnapshot,
        approval: ApprovalRecord,
    ) -> tuple[OrderIntent, ...]:
        """Create deterministic intents after independently rebuilding approval evidence."""
        trades = self.verify_approval(plan, snapshot, approval)
        if not approval.allowed:
            raise SafetyViolation("blocked approvals cannot produce dry-run order intents")
        intents: list[OrderIntent] = []
        for trade in trades:
            if trade.delta_quantity == 0:
                continue
            side: Literal["buy", "sell"] = "buy" if trade.delta_quantity > 0 else "sell"
            intents.append(
                OrderIntent(
                    approval_id=approval.approval_id,
                    plan_id=plan.plan_id,
                    portfolio_snapshot_id=snapshot.fingerprint(),
                    symbol=trade.symbol,
                    side=side,
                    quantity=abs(trade.delta_quantity),
                    target_weight=trade.target_weight,
                    reference_price=trade.reference_price,
                    previous_quantity=trade.previous_quantity,
                    client_order_id=self.client_order_id(approval.approval_id, trade.symbol),
                    reason_codes=("dry_run", "target_rebalance", "paper_only", self.settings.risk_policy_version),
                )
            )
        return tuple(intents)

    def submit_order(self, _: OrderIntent) -> None:
        """Fail closed even if a caller explicitly tries to submit an intent."""
        raise OrderSubmissionDisabled("V1.2 dry-run adapter cannot submit broker orders")
