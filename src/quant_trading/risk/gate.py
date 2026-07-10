"""Fail-closed target and turnover validation."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal

from ..config import Settings
from ..domain import PortfolioSnapshot, ProposedTrade, ResearchPlan, RiskEvent


def calculate_trade_turnover(trades: tuple[ProposedTrade, ...], snapshot: PortfolioSnapshot) -> Decimal:
    """Return rounded one-way traded notional as a fraction of account equity."""
    traded_notional = sum(
        (abs(trade.delta_quantity) * trade.reference_price for trade in trades), Decimal("0")
    )
    return traded_notional / snapshot.account_equity


def evaluate_weights(
    weights: Mapping[str, Decimal],
    settings: Settings,
    *,
    data_complete: bool,
    created_at: datetime,
    turnover: Decimal | None,
    bootstrap: bool = False,
    bootstrap_eligible: bool = False,
    require_turnover: bool = True,
) -> tuple[bool, tuple[RiskEvent, ...]]:
    """Return a complete deterministic risk decision for target weights."""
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
    if any(not weight.is_finite() for weight in weights.values()):
        events.append(
            RiskEvent(
                rule_name="finite_weights",
                severity="block",
                message="target weights must be finite",
                created_at=created_at,
            )
        )
    if any(weight < 0 for weight in weights.values() if weight.is_finite()):
        events.append(
            RiskEvent(
                rule_name="long_only",
                severity="block",
                message="negative target weight requested",
                created_at=created_at,
            )
        )
    oversized = {
        symbol: weight
        for symbol, weight in weights.items()
        if weight.is_finite() and weight > settings.max_single_name_weight
    }
    if oversized:
        events.append(
            RiskEvent(
                rule_name="max_single_name_weight",
                severity="block",
                message=f"oversized targets: {oversized}",
                created_at=created_at,
            )
        )
    finite_weights = (weight for weight in weights.values() if weight.is_finite())
    gross = sum(finite_weights, Decimal("0"))
    if gross > settings.max_gross_exposure:
        events.append(
            RiskEvent(
                rule_name="max_gross_exposure",
                severity="block",
                message=f"gross exposure {gross} exceeds {settings.max_gross_exposure}",
                created_at=created_at,
            )
        )
    if require_turnover and turnover is None:
        events.append(
            RiskEvent(
                rule_name="turnover_required",
                severity="block",
                message="execution approval requires measured turnover",
                created_at=created_at,
            )
        )
    if bootstrap and not bootstrap_eligible:
        events.append(
            RiskEvent(
                rule_name="bootstrap_eligibility",
                severity="block",
                message="bootstrap is allowed only for an explicitly all-cash portfolio snapshot",
                created_at=created_at,
            )
        )
    if bootstrap_eligible and not bootstrap and turnover is not None and turnover > 0:
        events.append(
            RiskEvent(
                rule_name="bootstrap_required",
                severity="block",
                message="an all-cash initial deployment requires explicit bootstrap approval",
                created_at=created_at,
            )
        )
    if turnover is not None:
        turnover_limit = settings.max_bootstrap_turnover if bootstrap else settings.max_daily_turnover
        if turnover > turnover_limit:
            events.append(
                RiskEvent(
                    rule_name="max_bootstrap_turnover" if bootstrap else "max_daily_turnover",
                    severity="block",
                    message=f"turnover {turnover} exceeds {turnover_limit}",
                    created_at=created_at,
                )
            )
        else:
            events.append(
                RiskEvent(
                    rule_name="bootstrap_turnover" if bootstrap else "daily_turnover",
                    severity="info",
                    message=f"turnover {turnover} is within {turnover_limit}",
                    created_at=created_at,
                )
            )
    elif not require_turnover:
        events.append(
            RiskEvent(
                rule_name="research_only",
                severity="info",
                message="research plan has no portfolio snapshot and cannot produce intents",
                created_at=created_at,
            )
        )
    events.append(
        RiskEvent(
            rule_name="v1_2_dry_run_only",
            severity="info",
            message="V1.2 is dry-run only; broker order submission is disabled",
            created_at=created_at,
        )
    )
    allowed = not any(event.severity == "block" for event in events)
    return allowed, tuple(events)


def evaluate_approval(
    plan: ResearchPlan,
    snapshot: PortfolioSnapshot,
    trades: tuple[ProposedTrade, ...],
    settings: Settings,
    *,
    bootstrap: bool,
    created_at: datetime,
) -> tuple[bool, tuple[RiskEvent, ...], Decimal]:
    """Recompute the complete execution-approval decision from immutable inputs."""
    events: list[RiskEvent] = []
    if plan.config_hash != settings.fingerprint():
        events.append(
            RiskEvent(
                rule_name="config_fingerprint",
                severity="block",
                message="plan configuration does not match the active risk policy",
                created_at=created_at,
            )
        )
    if snapshot.captured_at > plan.decision_ts:
        events.append(
            RiskEvent(
                rule_name="portfolio_snapshot_future",
                severity="block",
                message="portfolio snapshot was captured after the plan decision timestamp",
                created_at=created_at,
            )
        )
    elif plan.decision_ts - snapshot.captured_at > timedelta(minutes=settings.max_portfolio_snapshot_age_minutes):
        events.append(
            RiskEvent(
                rule_name="portfolio_snapshot_stale",
                severity="block",
                message="portfolio snapshot is too old for execution approval",
                created_at=created_at,
            )
        )
    else:
        events.append(
            RiskEvent(
                rule_name="portfolio_snapshot_fresh",
                severity="info",
                message="portfolio snapshot is within the configured freshness window",
                created_at=created_at,
            )
        )
    turnover = calculate_trade_turnover(trades, snapshot)
    weights_allowed, weight_events = evaluate_weights(
        plan.weight_map(),
        settings,
        data_complete=True,
        created_at=created_at,
        turnover=turnover,
        bootstrap=bootstrap,
        bootstrap_eligible=snapshot.is_all_cash(),
        require_turnover=True,
    )
    events.extend(weight_events)
    allowed = weights_allowed and not any(event.severity == "block" for event in events)
    return allowed, tuple(events), turnover
