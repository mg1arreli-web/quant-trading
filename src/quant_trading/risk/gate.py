"""Fail-closed plan validation."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ..config import Settings
from ..domain import RiskEvent


def evaluate_weights(
    weights: dict[str, Decimal],
    settings: Settings,
    *,
    data_complete: bool,
    created_at: datetime,
    turnover: Decimal | None = None,
) -> tuple[bool, tuple[RiskEvent, ...]]:
    """Return an allow/blocked decision and complete deterministic audit trail for targets."""
    events: list[RiskEvent] = []
    if not data_complete:
        events.append(
            RiskEvent(
                rule_name="data_complete",
                severity="block",
                message="required market data is incomplete",
                created_at=created_at,
            )
        )
    if any(weight < 0 for weight in weights.values()):
        events.append(
            RiskEvent(
                rule_name="long_only",
                severity="block",
                message="negative target weight requested",
                created_at=created_at,
            )
        )
    oversized = {symbol: weight for symbol, weight in weights.items() if weight > settings.max_single_name_weight}
    if oversized:
        events.append(
            RiskEvent(
                rule_name="max_single_name_weight",
                severity="block",
                message=f"oversized targets: {oversized}",
                created_at=created_at,
            )
        )
    gross = sum(weights.values(), Decimal("0"))
    if gross > settings.max_gross_exposure:
        events.append(
            RiskEvent(
                rule_name="max_gross_exposure",
                severity="block",
                message=f"gross exposure {gross} exceeds {settings.max_gross_exposure}",
                created_at=created_at,
            )
        )
    if turnover is not None and turnover > settings.max_daily_turnover:
        events.append(
            RiskEvent(
                rule_name="max_daily_turnover",
                severity="block",
                message=f"turnover {turnover} exceeds {settings.max_daily_turnover}",
                created_at=created_at,
            )
        )
    events.append(
        RiskEvent(
            rule_name="v1_paper_only",
            severity="info",
            message="V1.1 is dry-run only; broker order submission is disabled",
            created_at=created_at,
        )
    )
    return not any(event.severity == "block" for event in events), tuple(events)
