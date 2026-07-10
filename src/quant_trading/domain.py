"""Immutable domain models used by research, planning, risk, and dry-run execution."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PLAN_NAMESPACE = UUID("9e759997-87a8-4e29-8d58-848f93e27550")


class FactorSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    strategy_id: str
    symbol: str
    market_date: date
    decision_ts: datetime
    available_at: datetime
    data_version: str
    values: dict[str, Decimal]

    @field_validator("decision_ts", "available_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def require_available_before_decision(self) -> "FactorSnapshot":
        if self.available_at > self.decision_ts:
            raise ValueError("available_at cannot be after decision_ts")
        return self


class RiskEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_name: str
    severity: Literal["info", "warning", "block"]
    message: str
    created_at: datetime


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    plan_id: UUID
    strategy_id: str
    market_date: date
    decision_ts: datetime
    execution_after: datetime
    data_version: str
    strategy_version: str
    config_hash: str
    target_weights: dict[str, Decimal]
    cash_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    status: Literal["approved", "blocked"]
    risk_events: tuple[RiskEvent, ...] = ()

    @field_validator("decision_ts", "execution_after")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def require_execution_after_decision(self) -> "ExecutionPlan":
        if self.execution_after < self.decision_ts:
            raise ValueError("execution_after cannot precede decision_ts")
        return self

    @classmethod
    def deterministic_id(
        cls,
        *,
        strategy_id: str,
        market_date: date,
        data_version: str,
        strategy_version: str,
        config_hash: str,
    ) -> UUID:
        seed = ":".join((strategy_id, market_date.isoformat(), data_version, strategy_version, config_hash))
        return uuid5(PLAN_NAMESPACE, seed)


class OrderIntent(BaseModel):
    model_config = ConfigDict(frozen=True)

    plan_id: UUID
    symbol: str
    side: Literal["buy", "sell"]
    quantity: Decimal = Field(gt=Decimal("0"))
    client_order_id: str = Field(min_length=12, max_length=48)
    reason_codes: tuple[str, ...]
