"""Orchestration for verified research plans, approvals, and dry-run bundles."""

from __future__ import annotations

import hashlib
import io
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

import pandas as pd
import pyarrow.parquet as pq

from .calendar import is_session, previous_session, session_open
from .config import Settings
from .data.validation import canonical_bars_sha256, require_latest_session_complete, visible_as_of
from .domain import (
    ApprovalRecord,
    DataArtifactRef,
    DryRunBundle,
    FactorSnapshot,
    FactorValue,
    PortfolioSnapshot,
    ResearchPlan,
    TargetAllocation,
    proposed_trade_digest,
)
from .errors import DataValidationError, SafetyViolation
from .execution.alpaca import AlpacaDryRunAdapter, propose_trades
from .identity import sha256_json
from .ledger import Ledger
from .risk.gate import evaluate_approval, evaluate_weights


def config_hash(settings: Settings) -> str:
    """Compatibility wrapper for the canonical settings fingerprint."""
    return settings.fingerprint()


def build_research_plan(
    *,
    strategy_id: str,
    strategy_version: str,
    market_date: date,
    decision_ts: datetime,
    execution_after: datetime,
    data_artifact: DataArtifactRef,
    bars: pd.DataFrame,
    data_payload: bytes,
    data_payload_format: Literal["csv", "parquet"],
    provenance: object,
    target_weights: dict[str, Decimal],
    settings: Settings,
) -> ResearchPlan:
    """Create a content-addressed research plan with no execution approval."""
    if not is_session(market_date):
        raise DataValidationError(f"market_date {market_date} is not an XNYS session")
    expected_open = session_open(market_date)
    if decision_ts != expected_open:
        raise DataValidationError(f"decision_ts must equal the XNYS open {expected_open.isoformat()}")
    expected_symbols = set(data_artifact.expected_symbols)
    unknown_targets = set(target_weights).difference(expected_symbols)
    if unknown_targets:
        raise DataValidationError(f"targets outside expected universe: {sorted(unknown_targets)}")
    checked = require_latest_session_complete(bars, expected_symbols=expected_symbols)
    expected_session = previous_session(market_date)
    actual_session = checked["session"].max().date()
    if actual_session != expected_session:
        raise DataValidationError(
            f"latest data session {actual_session} is stale for market date {market_date}; expected {expected_session}"
        )
    visible_as_of(checked, decision_ts)
    try:
        payload_bars = (
            pd.read_csv(io.BytesIO(data_payload))
            if data_payload_format == "csv"
            else pq.read_table(io.BytesIO(data_payload)).to_pandas()
        )
        payload_logical_digest = canonical_bars_sha256(payload_bars)
    except Exception as error:
        raise DataValidationError("data payload cannot be decoded using its declared format") from error
    payload_digest = hashlib.sha256(data_payload).hexdigest()
    provenance_digest = sha256_json(provenance)
    logical_digest = canonical_bars_sha256(checked)
    if logical_digest != data_artifact.sha256:
        raise DataValidationError("bar content does not match the supplied data-artifact digest")
    if payload_logical_digest != logical_digest:
        raise DataValidationError("decoded data payload does not match the supplied bar content")
    if payload_digest != data_artifact.payload_sha256:
        raise DataValidationError("data payload does not match the supplied data-artifact digest")
    if provenance_digest != data_artifact.provenance_sha256:
        raise DataValidationError("provenance does not match the supplied data-artifact digest")
    allowed, events = evaluate_weights(
        target_weights,
        settings,
        data_complete=True,
        created_at=decision_ts,
        turnover=None,
        require_turnover=False,
    )
    if not allowed:
        messages = "; ".join(event.message for event in events if event.severity == "block")
        raise SafetyViolation(f"research targets failed static risk validation: {messages}")
    targets = tuple(TargetAllocation(symbol=symbol, weight=weight) for symbol, weight in target_weights.items())
    gross = sum((target.weight for target in targets), Decimal("0"))
    cash_weight = Decimal("1") - gross
    fingerprint = settings.fingerprint()
    plan_id = ResearchPlan.deterministic_id(
        strategy_id=strategy_id,
        market_date=market_date,
        decision_ts=decision_ts,
        execution_after=execution_after,
        data_artifact=data_artifact,
        strategy_version=strategy_version,
        config_hash=fingerprint,
        targets=targets,
        cash_weight=cash_weight,
    )
    return ResearchPlan(
        plan_id=plan_id,
        strategy_id=strategy_id,
        market_date=market_date,
        decision_ts=decision_ts,
        execution_after=execution_after,
        data_artifact=data_artifact,
        strategy_version=strategy_version,
        config_hash=fingerprint,
        targets=targets,
        cash_weight=cash_weight,
        risk_events=events,
    )


def build_factor_snapshots(plan: ResearchPlan, bars: pd.DataFrame) -> tuple[FactorSnapshot, ...]:
    """Persist the exact target vector and data-availability clock for replay evidence."""
    checked = require_latest_session_complete(bars, expected_symbols=plan.data_artifact.expected_symbols)
    latest_session = checked["session"].max()
    expected_session = previous_session(plan.market_date)
    if latest_session.date() != expected_session:
        raise DataValidationError("factor snapshots must use the plan's actual previous XNYS session")
    visible_as_of(checked, plan.decision_ts)
    if canonical_bars_sha256(checked) != plan.data_artifact.sha256:
        raise DataValidationError("factor snapshots must use the research plan's verified data artifact")
    latest = checked[checked["session"] == latest_session].set_index("symbol")
    weights = plan.weight_map()
    return tuple(
        FactorSnapshot(
            strategy_id=plan.strategy_id,
            symbol=symbol,
            market_date=plan.market_date,
            decision_ts=plan.decision_ts,
            available_at=pd.Timestamp(latest.loc[symbol, "available_at"]).to_pydatetime(),
            data_version=plan.data_version,
            values=(FactorValue(name="target_weight", value=weights.get(symbol, Decimal("0"))),),
        )
        for symbol in plan.data_artifact.expected_symbols
    )


def approve_dry_run(
    plan: ResearchPlan,
    snapshot: PortfolioSnapshot,
    settings: Settings,
    *,
    bootstrap: bool,
) -> ApprovalRecord:
    """Create an immutable execution decision from rounded whole-share trades."""
    approval_time = plan.decision_ts
    trades = propose_trades(plan, snapshot)
    digest = proposed_trade_digest(trades)
    allowed, events, turnover = evaluate_approval(
        plan,
        snapshot,
        trades,
        settings,
        bootstrap=bootstrap,
        created_at=approval_time,
    )
    snapshot_id = snapshot.fingerprint()
    approval_id = ApprovalRecord.deterministic_id(
        plan_id=plan.plan_id,
        portfolio_snapshot_id=snapshot_id,
        policy_version=settings.risk_policy_version,
        config_hash=settings.fingerprint(),
        proposed_trade_digest_value=digest,
        turnover=turnover,
        bootstrap=bootstrap,
        allowed=allowed,
    )
    return ApprovalRecord(
        approval_id=approval_id,
        plan_id=plan.plan_id,
        portfolio_snapshot_id=snapshot_id,
        policy_version=settings.risk_policy_version,
        config_hash=settings.fingerprint(),
        proposed_trade_digest=digest,
        turnover=turnover,
        bootstrap=bootstrap,
        allowed=allowed,
        created_at=approval_time,
        events=events,
    )


def persist_dry_run(
    plan: ResearchPlan,
    snapshot: PortfolioSnapshot,
    approval: ApprovalRecord,
    settings: Settings,
    ledger: Ledger,
    *,
    factor_snapshots: tuple[FactorSnapshot, ...],
) -> DryRunBundle:
    """Build and atomically persist one complete dry-run evidence bundle."""
    intents = (
        AlpacaDryRunAdapter(settings).build_intents(plan, snapshot, approval) if approval.allowed else ()
    )
    bundle = DryRunBundle(
        bundle_id=DryRunBundle.deterministic_id(approval.approval_id, intents),
        plan=plan,
        portfolio_snapshot=snapshot,
        approval=approval,
        factor_snapshots=factor_snapshots,
        intents=intents,
    )
    ledger.record_dry_run_bundle(bundle, settings)
    return bundle


def default_decision_timestamp(market_date: date) -> datetime:
    """Return the calendar-provided XNYS open timestamp in UTC."""
    return session_open(market_date)
