"""Immutable evidence records for research plans and dry-run approvals."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .identity import canonical_json, sha256_json

PLAN_NAMESPACE = UUID("2f82db1c-1607-4f95-9c23-91b378cb5cc2")
APPROVAL_NAMESPACE = UUID("b16ea82c-a723-48a5-a174-3af61015cb48")
BUNDLE_NAMESPACE = UUID("e0f71c06-e290-462c-9888-9037b3ca2f47")
IMMUTABLE_CONFIG = ConfigDict(frozen=True, allow_inf_nan=False)


def _normalized_symbol(value: str) -> str:
    symbol = value.strip().upper()
    if not symbol or any(character.isspace() for character in symbol):
        raise ValueError("symbol must be non-empty and contain no whitespace")
    return symbol


def _sha256(payload: object) -> str:
    return sha256_json(payload)


class FactorValue(BaseModel):
    model_config = IMMUTABLE_CONFIG

    name: str = Field(min_length=1)
    value: Decimal


class FactorSnapshot(BaseModel):
    model_config = IMMUTABLE_CONFIG

    strategy_id: str = Field(min_length=1)
    symbol: str
    market_date: date
    decision_ts: datetime
    available_at: datetime
    data_version: str
    values: tuple[FactorValue, ...] = Field(min_length=1)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalized_symbol(value)

    @field_validator("decision_ts", "available_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @field_validator("values")
    @classmethod
    def canonicalize_values(cls, values: tuple[FactorValue, ...]) -> tuple[FactorValue, ...]:
        names = [value.name for value in values]
        if len(names) != len(set(names)):
            raise ValueError("factor value names must be unique")
        return tuple(sorted(values, key=lambda value: value.name))

    @model_validator(mode="after")
    def require_available_before_decision(self) -> "FactorSnapshot":
        if self.available_at > self.decision_ts:
            raise ValueError("available_at cannot be after decision_ts")
        return self


class TargetAllocation(BaseModel):
    model_config = IMMUTABLE_CONFIG

    symbol: str
    weight: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalized_symbol(value)


class PositionSnapshot(BaseModel):
    model_config = IMMUTABLE_CONFIG

    symbol: str
    quantity: Decimal = Field(ge=Decimal("0"))
    reference_price: Decimal = Field(gt=Decimal("0"))

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalized_symbol(value)

    @field_validator("quantity")
    @classmethod
    def require_whole_shares(cls, value: Decimal) -> Decimal:
        if value != value.to_integral_value():
            raise ValueError("V1.2 portfolio quantities must be whole shares")
        return value


class PortfolioSnapshot(BaseModel):
    model_config = IMMUTABLE_CONFIG

    captured_at: datetime
    source: Literal["manual", "fixture", "paper_read_only"]
    account_id: str = Field(min_length=1)
    currency: Literal["USD"] = "USD"
    account_equity: Decimal = Field(gt=Decimal("0"))
    positions: tuple[PositionSnapshot, ...]

    @field_validator("captured_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("captured_at must be timezone-aware")
        return value

    @field_validator("account_id")
    @classmethod
    def normalize_account_id(cls, value: str) -> str:
        account_id = value.strip()
        if not account_id:
            raise ValueError("account_id cannot be blank")
        return account_id

    @field_validator("positions")
    @classmethod
    def canonicalize_positions(cls, positions: tuple[PositionSnapshot, ...]) -> tuple[PositionSnapshot, ...]:
        symbols = [position.symbol for position in positions]
        if len(symbols) != len(set(symbols)):
            raise ValueError("portfolio snapshot symbols must be unique")
        return tuple(sorted(positions, key=lambda position: position.symbol))

    @model_validator(mode="after")
    def require_unlevered_snapshot(self) -> "PortfolioSnapshot":
        gross_notional = sum(
            (position.quantity * position.reference_price for position in self.positions), Decimal("0")
        )
        if gross_notional > self.account_equity:
            raise ValueError("V1.2 portfolio snapshots cannot contain leveraged long exposure")
        return self

    def fingerprint(self) -> str:
        return _sha256(self)

    def position_map(self) -> dict[str, PositionSnapshot]:
        return {position.symbol: position for position in self.positions}

    def is_all_cash(self) -> bool:
        return all(position.quantity == 0 for position in self.positions)


class DataArtifactRef(BaseModel):
    model_config = IMMUTABLE_CONFIG

    dataset: str = Field(min_length=1)
    data_version: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provenance_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    canonicalization_version: Literal[1] = 1
    expected_symbols: tuple[str, ...]
    universe_policy: Literal["frozen_static_ticker_universe"] = "frozen_static_ticker_universe"

    @field_validator("expected_symbols")
    @classmethod
    def canonicalize_symbols(cls, symbols: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(sorted(_normalized_symbol(symbol) for symbol in symbols))
        if not normalized:
            raise ValueError("expected_symbols cannot be empty")
        if len(normalized) != len(set(normalized)):
            raise ValueError("expected_symbols must be unique")
        return normalized


class RiskEvent(BaseModel):
    model_config = IMMUTABLE_CONFIG

    rule_name: str
    severity: Literal["info", "warning", "block"]
    message: str
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        return value


class ResearchPlan(BaseModel):
    model_config = IMMUTABLE_CONFIG

    plan_id: UUID
    strategy_id: str = Field(min_length=1)
    market_date: date
    decision_ts: datetime
    execution_after: datetime
    data_artifact: DataArtifactRef
    strategy_version: str = Field(min_length=1)
    config_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    targets: tuple[TargetAllocation, ...]
    cash_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    risk_events: tuple[RiskEvent, ...]

    @field_validator("decision_ts", "execution_after")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @field_validator("targets")
    @classmethod
    def canonicalize_targets(cls, targets: tuple[TargetAllocation, ...]) -> tuple[TargetAllocation, ...]:
        symbols = [target.symbol for target in targets]
        if len(symbols) != len(set(symbols)):
            raise ValueError("target symbols must be unique")
        return tuple(sorted(targets, key=lambda target: target.symbol))

    @model_validator(mode="after")
    def validate_plan_contract(self) -> "ResearchPlan":
        if self.execution_after < self.decision_ts:
            raise ValueError("execution_after cannot precede decision_ts")
        gross = sum((target.weight for target in self.targets), Decimal("0"))
        if gross + self.cash_weight != Decimal("1"):
            raise ValueError("cash weight must exactly complement target gross exposure")
        if any(target.symbol not in self.data_artifact.expected_symbols for target in self.targets):
            raise ValueError("targets must belong to the expected universe")
        if any(event.severity == "block" for event in self.risk_events):
            raise ValueError("research plans cannot contain blocking risk events")
        event_names = [event.rule_name for event in self.risk_events]
        if len(event_names) != len(set(event_names)):
            raise ValueError("research plan risk-event rule names must be unique")
        if self.plan_id != self.expected_id():
            raise ValueError("plan_id does not match the canonical research-plan identity")
        return self

    @property
    def data_version(self) -> str:
        return self.data_artifact.data_version

    def weight_map(self) -> dict[str, Decimal]:
        return {target.symbol: target.weight for target in self.targets}

    def expected_id(self) -> UUID:
        return self.deterministic_id(
            strategy_id=self.strategy_id,
            market_date=self.market_date,
            decision_ts=self.decision_ts,
            execution_after=self.execution_after,
            data_artifact=self.data_artifact,
            strategy_version=self.strategy_version,
            config_hash=self.config_hash,
            targets=self.targets,
            cash_weight=self.cash_weight,
        )

    @classmethod
    def deterministic_id(
        cls,
        *,
        strategy_id: str,
        market_date: date,
        decision_ts: datetime,
        execution_after: datetime,
        data_artifact: DataArtifactRef,
        strategy_version: str,
        config_hash: str,
        targets: tuple[TargetAllocation, ...],
        cash_weight: Decimal,
    ) -> UUID:
        canonical_targets = tuple(sorted(targets, key=lambda target: target.symbol))
        payload = {
            "schema": "research-plan-v2",
            "strategy_id": strategy_id,
            "market_date": market_date.isoformat(),
            "decision_ts": decision_ts,
            "execution_after": execution_after,
            "data_artifact": data_artifact,
            "strategy_version": strategy_version,
            "config_hash": config_hash,
            "targets": canonical_targets,
            "cash_weight": cash_weight,
        }
        return uuid5(PLAN_NAMESPACE, canonical_json(payload))


class ProposedTrade(BaseModel):
    model_config = IMMUTABLE_CONFIG

    symbol: str
    target_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    reference_price: Decimal = Field(gt=Decimal("0"))
    previous_quantity: Decimal = Field(ge=Decimal("0"))
    target_quantity: Decimal = Field(ge=Decimal("0"))
    delta_quantity: Decimal

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalized_symbol(value)

    @model_validator(mode="after")
    def require_integral_consistency(self) -> "ProposedTrade":
        for value in (self.previous_quantity, self.target_quantity, self.delta_quantity):
            if value != value.to_integral_value():
                raise ValueError("V1.2 dry-run quantities must be whole shares")
        if self.target_quantity - self.previous_quantity != self.delta_quantity:
            raise ValueError("delta quantity must match target minus previous quantity")
        return self


def proposed_trade_digest(trades: tuple[ProposedTrade, ...]) -> str:
    canonical = sorted(trades, key=lambda trade: trade.symbol)
    return _sha256(canonical)


class ApprovalRecord(BaseModel):
    model_config = IMMUTABLE_CONFIG

    approval_id: UUID
    plan_id: UUID
    portfolio_snapshot_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_version: str = Field(min_length=1)
    config_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    proposed_trade_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    turnover: Decimal = Field(ge=Decimal("0"))
    bootstrap: bool
    allowed: bool
    created_at: datetime
    events: tuple[RiskEvent, ...]

    @field_validator("created_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def decision_matches_events(self) -> "ApprovalRecord":
        blocked = any(event.severity == "block" for event in self.events)
        if self.allowed == blocked:
            raise ValueError("approval must agree with block events")
        event_names = [event.rule_name for event in self.events]
        if len(event_names) != len(set(event_names)):
            raise ValueError("approval risk-event rule names must be unique")
        if self.approval_id != self.expected_id():
            raise ValueError("approval_id does not match the canonical approval identity")
        return self

    def expected_id(self) -> UUID:
        return self.deterministic_id(
            plan_id=self.plan_id,
            portfolio_snapshot_id=self.portfolio_snapshot_id,
            policy_version=self.policy_version,
            config_hash=self.config_hash,
            proposed_trade_digest_value=self.proposed_trade_digest,
            turnover=self.turnover,
            bootstrap=self.bootstrap,
            allowed=self.allowed,
        )

    @classmethod
    def deterministic_id(
        cls,
        *,
        plan_id: UUID,
        portfolio_snapshot_id: str,
        policy_version: str,
        config_hash: str,
        proposed_trade_digest_value: str,
        turnover: Decimal,
        bootstrap: bool,
        allowed: bool,
    ) -> UUID:
        payload = {
            "schema": "approval-record-v2",
            "plan_id": str(plan_id),
            "portfolio_snapshot_id": portfolio_snapshot_id,
            "policy_version": policy_version,
            "config_hash": config_hash,
            "proposed_trade_digest": proposed_trade_digest_value,
            "turnover": turnover,
            "bootstrap": bootstrap,
            "allowed": allowed,
        }
        return uuid5(APPROVAL_NAMESPACE, canonical_json(payload))


def deterministic_client_order_id(approval_id: UUID, symbol: str) -> str:
    normalized_symbol = _normalized_symbol(symbol)
    digest = sha256_json({"approval_id": approval_id, "symbol": normalized_symbol})
    return f"dry-{digest[:40]}"


class OrderIntent(BaseModel):
    model_config = IMMUTABLE_CONFIG

    approval_id: UUID
    plan_id: UUID
    portfolio_snapshot_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    symbol: str
    side: Literal["buy", "sell"]
    quantity: Decimal = Field(gt=Decimal("0"))
    target_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    reference_price: Decimal = Field(gt=Decimal("0"))
    previous_quantity: Decimal = Field(ge=Decimal("0"))
    client_order_id: str = Field(min_length=12, max_length=48)
    reason_codes: tuple[str, ...]

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return _normalized_symbol(value)

    @model_validator(mode="after")
    def validate_intent(self) -> "OrderIntent":
        for value in (self.quantity, self.previous_quantity):
            if value != value.to_integral_value():
                raise ValueError("V1.2 dry-run intent quantities must be whole shares")
        if self.client_order_id != deterministic_client_order_id(self.approval_id, self.symbol):
            raise ValueError("client_order_id does not match the canonical dry-run identity")
        if not self.reason_codes or len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("reason_codes must be non-empty and unique")
        return self


class DryRunBundle(BaseModel):
    model_config = IMMUTABLE_CONFIG

    bundle_id: UUID
    plan: ResearchPlan
    portfolio_snapshot: PortfolioSnapshot
    approval: ApprovalRecord
    factor_snapshots: tuple[FactorSnapshot, ...] = ()
    intents: tuple[OrderIntent, ...] = ()

    @model_validator(mode="after")
    def validate_lineage(self) -> "DryRunBundle":
        snapshot_id = self.portfolio_snapshot.fingerprint()
        if self.approval.plan_id != self.plan.plan_id:
            raise ValueError("approval must reference the bundled research plan")
        if self.approval.portfolio_snapshot_id != snapshot_id:
            raise ValueError("approval must reference the bundled portfolio snapshot")
        if not self.approval.allowed and self.intents:
            raise ValueError("blocked approvals cannot contain intents")
        expected_factor_symbols = set(self.plan.data_artifact.expected_symbols)
        factor_symbols = {snapshot.symbol for snapshot in self.factor_snapshots}
        if factor_symbols != expected_factor_symbols or len(factor_symbols) != len(self.factor_snapshots):
            raise ValueError("dry-run bundle must contain one factor snapshot per expected symbol")
        for factor_snapshot in self.factor_snapshots:
            if (
                factor_snapshot.strategy_id != self.plan.strategy_id
                or factor_snapshot.market_date != self.plan.market_date
                or factor_snapshot.decision_ts != self.plan.decision_ts
                or factor_snapshot.data_version != self.plan.data_version
            ):
                raise ValueError("factor snapshot lineage does not match the dry-run plan")
        for intent in self.intents:
            if (
                intent.approval_id != self.approval.approval_id
                or intent.plan_id != self.plan.plan_id
                or intent.portfolio_snapshot_id != snapshot_id
            ):
                raise ValueError("intent lineage does not match the dry-run bundle")
        if self.bundle_id != self.deterministic_id(self.approval.approval_id, self.intents):
            raise ValueError("bundle_id does not match the canonical dry-run identity")
        return self

    @classmethod
    def deterministic_id(cls, approval_id: UUID, intents: tuple[OrderIntent, ...]) -> UUID:
        payload = {
            "schema": "dry-run-bundle-v2",
            "approval_id": str(approval_id),
            "intents": intents,
        }
        return uuid5(BUNDLE_NAMESPACE, canonical_json(payload))


class RunAttempt(BaseModel):
    model_config = IMMUTABLE_CONFIG

    attempt_id: UUID
    command: str
    started_at: datetime
    finished_at: datetime
    outcome: Literal["completed", "failed"]
    error_type: str | None = None
    error_message: str | None = None

    @field_validator("started_at", "finished_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("run-attempt timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_attempt(self) -> "RunAttempt":
        if self.finished_at < self.started_at:
            raise ValueError("run attempt cannot finish before it starts")
        if self.outcome == "failed" and not self.error_type:
            raise ValueError("failed run attempts require an error type")
        return self
