from __future__ import annotations

from decimal import Decimal

from quant_trading.strategy.v2 import (
    DiversifiedRiskSpec,
    DiversifiedRiskStrategy,
    full_activation_spec,
    strategy_fingerprint,
)


def test_full_activation_spec_is_more_offensive_than_v21() -> None:
    baseline = DiversifiedRiskSpec()
    full = full_activation_spec()

    assert full.strategy_id == "diversified-risk-full-activation"
    assert full.rebalance_cadence == "weekly"
    assert full.max_gross_exposure == Decimal("0.98")
    assert full.risk_off_scale == Decimal("0.90")
    assert full.max_single_name_weight == Decimal("0.25")
    assert full.max_gross_exposure > baseline.max_gross_exposure
    assert full.risk_off_scale > baseline.risk_off_scale
    assert sum(dict(full.sleeve_budgets).values(), Decimal("0")) == full.max_gross_exposure
    assert strategy_fingerprint(full) != strategy_fingerprint(baseline)


def test_full_activation_strategy_constructs() -> None:
    strategy = DiversifiedRiskStrategy(full_activation_spec())
    assert strategy.spec.strategy_id == "diversified-risk-full-activation"
    assert strategy.fingerprint
