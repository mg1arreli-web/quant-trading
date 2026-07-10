"""Validated configuration with an intentionally non-bypassable V1.2 dry-run boundary."""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .errors import SafetyViolation
from .identity import sha256_json


class Settings(BaseModel):
    """Runtime configuration for the V1.2 research, planning, and dry-run paths.

    The model deliberately has no valid configuration that enables broker order submission.
    """

    model_config = ConfigDict(frozen=True)

    environment: Literal["paper"] = "paper"
    dry_run: bool = True
    order_submission_enabled: bool = False
    risk_policy_version: Literal["v1.2"] = "v1.2"
    db_path: Path = Path("data/ledger-v2.sqlite3")
    data_path: Path = Path("data")
    max_single_name_weight: Decimal = Field(default=Decimal("0.20"), ge=Decimal("0"), le=Decimal("1"))
    max_gross_exposure: Decimal = Field(default=Decimal("0.60"), ge=Decimal("0"), le=Decimal("1"))
    max_daily_turnover: Decimal = Field(default=Decimal("0.20"), ge=Decimal("0"), le=Decimal("1"))
    max_bootstrap_turnover: Decimal = Field(default=Decimal("0.60"), ge=Decimal("0"), le=Decimal("1"))
    max_portfolio_snapshot_age_minutes: int = Field(default=60, ge=1, le=1440)
    slippage_bps: Decimal = Field(default=Decimal("5"), ge=Decimal("0"), le=Decimal("1000"))
    commission_per_share: Decimal = Field(default=Decimal("0.005"), ge=Decimal("0"), le=Decimal("10"))
    commission_minimum: Decimal = Field(default=Decimal("1"), ge=Decimal("0"), le=Decimal("100"))

    @model_validator(mode="after")
    def enforce_v1_paper_only(self) -> "Settings":
        if self.environment != "paper":
            raise SafetyViolation("V1.2 only supports environment='paper'.")
        if not self.dry_run:
            raise SafetyViolation("V1.2 requires dry_run=True.")
        if self.order_submission_enabled:
            raise SafetyViolation("V1.2 does not permit order submission.")
        if self.max_bootstrap_turnover < self.max_daily_turnover:
            raise SafetyViolation("bootstrap turnover cannot be lower than the daily turnover limit")
        if self.max_bootstrap_turnover > self.max_gross_exposure:
            raise SafetyViolation("bootstrap turnover cannot exceed maximum gross exposure")
        return self

    def fingerprint(self) -> str:
        """Hash risk behavior while excluding machine-local output paths."""
        payload = self.model_dump(mode="python")
        payload.pop("db_path", None)
        payload.pop("data_path", None)
        return sha256_json(payload)

    @classmethod
    def from_env(cls) -> "Settings":
        """Load only explicitly supported environment variables.

        Any attempt to opt into live mode or submission is rejected by model validation.
        """

        def get_bool(name: str, default: bool) -> bool:
            value = os.getenv(name)
            if value is None:
                return default
            return value.strip().lower() in {"1", "true", "yes", "on"}

        values: dict[str, Any] = {
            "environment": os.getenv("QUANT_ENVIRONMENT", "paper"),
            "dry_run": get_bool("QUANT_DRY_RUN", True),
            "order_submission_enabled": get_bool("QUANT_ORDER_SUBMISSION_ENABLED", False),
        }
        if db_path := os.getenv("QUANT_DB_PATH"):
            values["db_path"] = Path(db_path)
        if data_path := os.getenv("QUANT_DATA_PATH"):
            values["data_path"] = Path(data_path)
        return cls(**values)
