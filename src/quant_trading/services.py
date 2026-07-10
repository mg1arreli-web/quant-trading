"""Planning orchestration that links factor data, risk controls, ledger, and dry-run intents."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd

from .calendar import is_session, previous_session
from .config import Settings
from .data.validation import require_latest_session_complete, visible_as_of
from .domain import ExecutionPlan
from .errors import DataValidationError
from .execution.alpaca import AlpacaDryRunAdapter
from .ledger import Ledger
from .risk.gate import evaluate_weights


def config_hash(settings: Settings) -> str:
    """Hash strategy/risk behavior, excluding machine-local output paths."""
    payload = settings.model_dump(mode="json")
    payload.pop("db_path", None)
    payload.pop("data_path", None)
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def build_plan(
    *,
    strategy_id: str,
    strategy_version: str,
    market_date: date,
    decision_ts: datetime,
    execution_after: datetime,
    data_version: str,
    bars: pd.DataFrame,
    target_weights: dict[str, Decimal],
    settings: Settings,
) -> ExecutionPlan:
    """Create a risk-audited immutable plan, never an executable broker request."""
    if not is_session(market_date):
        raise DataValidationError(f"market_date {market_date} is not an NYSE session")
    checked = require_latest_session_complete(bars, required_symbols=set(target_weights))
    expected_session = previous_session(market_date)
    actual_session = checked["session"].max().date()
    if actual_session != expected_session:
        raise DataValidationError(
            f"latest data session {actual_session} is stale for market date {market_date}; expected {expected_session}"
        )
    visible_as_of(checked, decision_ts)
    data_complete = not checked.empty
    allowed, events = evaluate_weights(target_weights, settings, data_complete=data_complete, created_at=decision_ts)
    cfg_hash = config_hash(settings)
    plan_id = ExecutionPlan.deterministic_id(
        strategy_id=strategy_id,
        market_date=market_date,
        data_version=data_version,
        strategy_version=strategy_version,
        config_hash=cfg_hash,
    )
    gross = sum(target_weights.values(), Decimal("0"))
    return ExecutionPlan(
        plan_id=plan_id,
        strategy_id=strategy_id,
        market_date=market_date,
        decision_ts=decision_ts,
        execution_after=execution_after,
        data_version=data_version,
        strategy_version=strategy_version,
        config_hash=cfg_hash,
        target_weights=target_weights,
        cash_weight=max(Decimal("0"), Decimal("1") - gross),
        status="approved" if allowed else "blocked",
        risk_events=events,
    )


def persist_dry_run(
    plan: ExecutionPlan,
    prices: dict[str, Decimal],
    settings: Settings,
    ledger: Ledger,
    *,
    account_equity: Decimal,
    current_quantities: dict[str, Decimal],
) -> list[str]:
    """Persist plan and deterministic intents. Submission is impossible in this function."""
    ledger.record_plan(plan)
    if plan.status != "approved":
        return []
    adapter = AlpacaDryRunAdapter(settings)
    intents = adapter.build_intents(plan, prices, current_quantities, account_equity)
    for intent in intents:
        ledger.record_order_intent(intent)
    return [intent.client_order_id for intent in intents]


def default_decision_timestamp(market_date: date) -> datetime:
    """A UTC timestamp representing the next NYSE opening boundary for fixtures/CLI use."""
    return datetime.combine(market_date, time(9, 30), tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
