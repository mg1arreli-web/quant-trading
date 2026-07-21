from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pandas as pd
import pytest

from quant_trading.errors import DataValidationError
from quant_trading.research.backtest import StrategyContext, StrategyDecision
from quant_trading.strategy.v2 import (
    V2_UNIVERSE,
    DiversifiedRiskSpec,
    DiversifiedRiskStrategy,
    _allocate_capped,
    strategy_fingerprint,
    tradable_members,
    universe_fingerprint,
    universe_symbols,
    validate_decision_evidence,
    validate_decision_schedule,
)


def make_context(
    *,
    observations: int = 127,
    direction: float = 1.0,
    spy_direction: float | None = None,
    decision_session: str = "2026-01-30",
    execution_session: str = "2026-02-02",
    omit_symbol: str | None = None,
) -> StrategyContext:
    sessions = pd.bdate_range(end=decision_session, periods=observations, tz="UTC")
    rows = []
    for symbol_index, symbol in enumerate(universe_symbols()):
        if symbol == omit_symbol:
            continue
        symbol_direction = spy_direction if symbol == "SPY" and spy_direction is not None else direction
        daily_move = symbol_direction * (0.0005 + symbol_index * 0.000001)
        for index, session in enumerate(sessions):
            rows.append(
                {
                    "session": session,
                    "symbol": symbol,
                    "close": 100 * (1 + daily_move) ** index,
                }
            )
    return StrategyContext(
        history=pd.DataFrame(rows),
        decision_session=pd.Timestamp(decision_session, tz="UTC"),
        execution_session=pd.Timestamp(execution_session, tz="UTC"),
    )


def test_v2_universe_and_budgets_are_frozen() -> None:
    spec = DiversifiedRiskSpec()

    assert len(V2_UNIVERSE) == 25
    assert len(tradable_members()) == 22
    assert spec.strategy_id == "diversified-risk-v2.1"
    assert spec.rebalance_cadence == "monthly"
    assert spec.use_trend is False
    assert sum(dict(spec.sleeve_budgets).values(), Decimal("0")) == Decimal("0.60")
    assert {member.symbol for member in V2_UNIVERSE if member.role == "benchmark_only"} == {
        "IWM",
        "QQQ",
        "SPY",
    }


def test_v2_requires_127_closes_for_126_session_return() -> None:
    decision = DiversifiedRiskStrategy()(make_context(observations=126))

    assert decision.action == "hold"
    assert "requires_127_closes" in decision.reason_codes


def test_v2_holds_inside_same_month_by_default() -> None:
    decision = DiversifiedRiskStrategy()(make_context(decision_session="2026-01-20", execution_session="2026-01-21"))

    assert decision.action == "hold"
    assert decision.reason_codes == ("scheduled_hold", "monthly_cadence")


def test_v2_weekly_cadence_holds_inside_same_iso_week() -> None:
    strategy = DiversifiedRiskStrategy(
        replace(DiversifiedRiskSpec(), rebalance_cadence="weekly", strategy_id="diversified-risk-v2")
    )
    decision = strategy(make_context(decision_session="2026-01-20", execution_session="2026-01-21"))

    assert decision.action == "hold"
    assert decision.reason_codes == ("scheduled_hold", "weekly_cadence")


def test_v2_monthly_cadence_holds_within_month_and_rebalances_at_boundary() -> None:
    strategy = DiversifiedRiskStrategy()

    hold = strategy(make_context(decision_session="2026-01-20", execution_session="2026-01-21"))
    rebalance = strategy(make_context(decision_session="2026-01-30", execution_session="2026-02-02"))

    assert hold.action == "hold"
    assert hold.reason_codes == ("scheduled_hold", "monthly_cadence")
    assert rebalance.action == "rebalance"
    assert "monthly_rebalance" in rebalance.reason_codes
    for decision_session, execution_session in (
        ("2024-12-27", "2024-12-30"),
        ("2024-12-31", "2025-01-02"),
        ("2024-02-28", "2024-02-29"),
        ("2024-02-29", "2024-03-01"),
    ):
        decision = strategy(make_context(decision_session=decision_session, execution_session=execution_session))
        assert decision.action == ("hold" if decision_session[:7] == execution_session[:7] else "rebalance")
    validate_decision_schedule(
        hold,
        strategy.spec,
        pd.Timestamp("2026-01-20", tz="UTC"),
        pd.Timestamp("2026-01-21", tz="UTC"),
    )
    validate_decision_schedule(
        rebalance,
        strategy.spec,
        pd.Timestamp("2026-01-30", tz="UTC"),
        pd.Timestamp("2026-02-02", tz="UTC"),
    )


def test_v2_schedule_validator_rejects_forged_cadence_reason() -> None:
    strategy = DiversifiedRiskStrategy(replace(DiversifiedRiskSpec(), rebalance_cadence="monthly"))
    decision = strategy(make_context(decision_session="2026-01-30", execution_session="2026-02-02"))
    forged = replace(decision, reason_codes=("weekly_rebalance", "risk_on"))

    with pytest.raises(DataValidationError, match="cadence boundary"):
        validate_decision_schedule(
            forged,
            strategy.spec,
            pd.Timestamp("2026-01-30", tz="UTC"),
            pd.Timestamp("2026-02-02", tz="UTC"),
        )


@pytest.mark.parametrize("cadence", ["weekly", "monthly"])
def test_v2_schedule_validator_rejects_warmup_rebalance_forgery(cadence) -> None:
    spec = replace(DiversifiedRiskSpec(), rebalance_cadence=cadence)
    forged = StrategyDecision.rebalance(
        {"AAPL": Decimal("0.10")},
        reason_codes=("warmup", f"{cadence}_cadence"),
        strategy_fingerprint="forged",
    )

    with pytest.raises(DataValidationError, match="warmup decisions must be HOLD"):
        validate_decision_schedule(
            forged,
            spec,
            pd.Timestamp("2026-01-16", tz="UTC"),
            pd.Timestamp("2026-01-20", tz="UTC"),
        )


def test_v2_monthly_and_weekly_fingerprints_are_distinct() -> None:
    monthly = strategy_fingerprint(DiversifiedRiskSpec())
    weekly = strategy_fingerprint(
        replace(DiversifiedRiskSpec(), strategy_id="diversified-risk-v2", rebalance_cadence="weekly")
    )

    assert weekly != monthly


@pytest.mark.parametrize(
    ("decision_session", "execution_session"),
    [
        pytest.param("2026-01-16", "2026-01-20", id="holiday-shortened-week"),
        pytest.param("2026-12-31", "2027-01-04", id="iso-year-boundary"),
    ],
)
def test_v2_weekly_rebalances_once_week_changes(decision_session, execution_session) -> None:
    strategy = DiversifiedRiskStrategy(
        replace(
            DiversifiedRiskSpec(),
            strategy_id="diversified-risk-v2",
            rebalance_cadence="weekly",
        )
    )
    decision = strategy(
        make_context(decision_session=decision_session, execution_session=execution_session)
    )

    assert decision.action == "rebalance"
    assert sum(decision.weight_map().values(), Decimal("0")) == Decimal("0.60")


def test_v2_default_monthly_rebalances_at_month_boundary() -> None:
    decision = DiversifiedRiskStrategy()(
        make_context(decision_session="2026-01-30", execution_session="2026-02-02")
    )

    assert decision.action == "rebalance"
    assert "monthly_rebalance" in decision.reason_codes
    assert sum(decision.weight_map().values(), Decimal("0")) == Decimal("0.60")


def test_v2_risk_off_scales_all_active_sleeves_to_thirty_percent() -> None:
    decision = DiversifiedRiskStrategy()(make_context(direction=1.0, spy_direction=-1.0))

    assert decision.action == "rebalance"
    assert "risk_off" in decision.reason_codes
    assert abs(sum(decision.weight_map().values(), Decimal("0")) - Decimal("0.30")) < Decimal("1e-24")


def test_v2_scheduled_decision_persists_shadow_factors_and_risk_inputs() -> None:
    decision = DiversifiedRiskStrategy()(make_context(direction=1.0, spy_direction=-1.0))
    evidence = decision.evidence_map()

    assert evidence["trend_filter_enabled"] == "False"
    assert evidence["rebalance_cadence"] == "monthly"
    assert Decimal(evidence["risk_scale"]) == Decimal("0.50")
    assert float(evidence["target_gross"]) == pytest.approx(0.30)
    for symbol in universe_symbols():
        assert f"return_63:{symbol}" in evidence
        assert f"return_126:{symbol}" in evidence
        assert f"allocation_volatility:{symbol}" in evidence
    validated = validate_decision_evidence(decision, DiversifiedRiskSpec())
    assert validated.target_gross == sum(decision.weight_map().values(), Decimal("0"))


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("target_gross", "0.01", "does not match executable weights"),
        ("target_gross", "not-a-decimal", "must be a decimal"),
        ("budget_gross", "0.59", "does not match the strategy specification"),
        ("risk_scale", "0.01", "does not match the risk-state reason"),
        ("risk_state_gross_limit", "0.31", "risk-state gross evidence does not match"),
        ("trend_filter_enabled", "yes", "must be True or False"),
        ("trend_filter_enabled", "True", "does not match the strategy specification"),
        ("spy_return_126", "0", "does not match the per-symbol factor"),
        ("spy_volatility_20", "-0.01", "volatility evidence must be non-negative"),
        ("spy_volatility_20", "NaN", "must be finite"),
        ("rebalance_cadence", "daily", "must be weekly or monthly"),
        ("rebalance_cadence", "weekly", "does not match the strategy specification"),
    ],
)
def test_v2_decision_evidence_cannot_contradict_execution(key, value, message) -> None:
    strategy = DiversifiedRiskStrategy()
    decision = strategy(make_context(direction=1.0, spy_direction=-1.0))
    evidence = decision.evidence_map()
    evidence[key] = value
    forged = replace(decision, evidence=tuple(sorted(evidence.items())))

    with pytest.raises(DataValidationError, match=message):
        validate_decision_evidence(forged, strategy.spec, strategy.universe)


def test_v2_decision_evidence_requires_the_exact_factor_keyset() -> None:
    strategy = DiversifiedRiskStrategy()
    decision = strategy(make_context(direction=1.0, spy_direction=-1.0))
    evidence = decision.evidence_map()
    del evidence["return_63:AAPL"]
    evidence["unexpected"] = "1"
    forged = replace(decision, evidence=tuple(sorted(evidence.items())))

    with pytest.raises(DataValidationError, match=r"missing=\['return_63:AAPL'\].*unexpected=\['unexpected'\]"):
        validate_decision_evidence(forged, strategy.spec, strategy.universe)


def test_v2_decision_evidence_recomputes_risk_state_from_spy_factors() -> None:
    strategy = DiversifiedRiskStrategy()
    decision = strategy(make_context(direction=1.0, spy_direction=-1.0))
    evidence = decision.evidence_map()
    evidence["spy_return_126"] = "0.10"
    evidence["return_126:SPY"] = "0.10"
    forged = replace(decision, evidence=tuple(sorted(evidence.items())))

    with pytest.raises(DataValidationError, match="risk-state reason does not match the SPY factor evidence"):
        validate_decision_evidence(forged, strategy.spec, strategy.universe)


def test_v2_decision_evidence_rejects_holds_and_ambiguous_risk_state() -> None:
    strategy = DiversifiedRiskStrategy()
    hold = strategy(make_context(observations=126))
    with pytest.raises(DataValidationError, match="required only for rebalance decisions"):
        validate_decision_evidence(hold, strategy.spec, strategy.universe)

    decision = strategy(make_context(direction=1.0, spy_direction=-1.0))
    ambiguous = replace(decision, reason_codes=decision.reason_codes + ("risk_on",))
    with pytest.raises(DataValidationError, match="exactly one risk-state reason"):
        validate_decision_evidence(ambiguous, strategy.spec, strategy.universe)


def test_v2_rejected_trend_ablation_can_deliberately_rebalance_to_cash() -> None:
    strategy = DiversifiedRiskStrategy(replace(DiversifiedRiskSpec(), use_trend=True))
    decision = strategy(make_context(direction=-1.0))

    assert decision.action == "rebalance"
    assert decision.weight_map() == {}
    assert "all_trends_inactive" in decision.reason_codes


def test_v2_zero_volatility_uses_floor_when_trend_filter_is_disabled() -> None:
    spec = replace(DiversifiedRiskSpec(), use_trend=False, use_risk_state=False)
    decision = DiversifiedRiskStrategy(spec)(make_context(direction=0.0))

    assert decision.action == "rebalance"
    assert sum(decision.weight_map().values(), Decimal("0")) == Decimal("0.60")


def test_v2_missing_universe_symbol_fails_closed() -> None:
    with pytest.raises(DataValidationError, match="missing universe symbols.*XLF"):
        DiversifiedRiskStrategy()(make_context(omit_symbol="XLF"))


def test_v2_strategy_and_universe_changes_update_fingerprint() -> None:
    baseline = DiversifiedRiskSpec()
    changed = replace(baseline, risk_volatility_ceiling=Decimal("0.25"))
    changed_universe = tuple(
        replace(member, selection_reason="changed evidence") if member.symbol == "XLF" else member
        for member in V2_UNIVERSE
    )

    assert strategy_fingerprint(baseline) != strategy_fingerprint(changed)
    assert universe_fingerprint() != universe_fingerprint(changed_universe)
    assert strategy_fingerprint(baseline) != strategy_fingerprint(baseline, changed_universe)


def test_capped_allocator_rejects_an_infeasible_budget() -> None:
    with pytest.raises(DataValidationError, match="single-name cap cannot satisfy"):
        _allocate_capped({"AAPL": Decimal("1")}, Decimal("0.30"), Decimal("0.20"))


@pytest.mark.parametrize(
    ("scores", "budget", "cap", "message"),
    [
        ({"AAPL": Decimal("1")}, Decimal("-0.01"), Decimal("0.20"), "budget and cap are infeasible"),
        ({"AAPL": Decimal("0")}, Decimal("0.10"), Decimal("0.20"), "scores must be finite and positive"),
    ],
)
def test_capped_allocator_rejects_invalid_inputs(scores, budget, cap, message) -> None:
    with pytest.raises(DataValidationError, match=message):
        _allocate_capped(scores, budget, cap)


def test_capped_allocator_handles_empty_and_binding_cap_allocations() -> None:
    assert _allocate_capped({}, Decimal("0.10"), Decimal("0.20")) == {}
    assert _allocate_capped(
        {"AAPL": Decimal("10"), "MSFT": Decimal("1"), "NVDA": Decimal("1")},
        Decimal("0.50"),
        Decimal("0.20"),
    ) == {
        "AAPL": Decimal("0.20"),
        "MSFT": Decimal("0.15"),
        "NVDA": Decimal("0.15"),
    }


def test_v2_universe_rejects_identity_and_capacity_violations() -> None:
    growth_members = tuple(member for member in V2_UNIVERSE if member.sleeve == "growth")
    universes = [
        (V2_UNIVERSE + (V2_UNIVERSE[0],), "symbols must be unique"),
        (
            tuple(replace(member, sleeve="unknown") if member.symbol == "AAPL" else member for member in V2_UNIVERSE),
            "has no configured sleeve budget",
        ),
        (
            tuple(replace(member, sleeve="growth") if member.symbol == "SPY" else member for member in V2_UNIVERSE),
            "benchmark member SPY cannot have a tradable sleeve",
        ),
        (
            tuple(member for member in V2_UNIVERSE if member.sleeve != "growth") + growth_members[:0],
            "sleeve budget for growth exceeds its single-name-cap capacity",
        ),
        (tuple(member for member in V2_UNIVERSE if member.symbol != "SPY"), "requires SPY"),
    ]

    for universe, message in universes:
        with pytest.raises(ValueError, match=message):
            DiversifiedRiskStrategy(universe=universe)


@pytest.mark.parametrize(
    "changes",
    [
        {"short_lookback": 1},
        {"allocation_volatility_lookback": 1},
        {"annualization_sessions": 0},
        {"volatility_floor": Decimal("-0.01")},
        {"volatility_floor": Decimal("0")},
        {"risk_off_scale": Decimal("1.01")},
        {"max_single_name_weight": Decimal("0")},
        {"max_single_name_weight": Decimal("1.01")},
        {"max_gross_exposure": Decimal("0")},
        {"max_gross_exposure": Decimal("1.01"), "sleeve_budgets": (("growth", Decimal("1.01")),)},
        {"cash_return": Decimal("0.01")},
        {"rebalance_cadence": "daily"},
        {"allocation_volatility_lookback": 127},
        {"risk_volatility_lookback": 127},
        {"sleeve_budgets": (("growth", Decimal("0.30")), ("growth", Decimal("0.30")))},
        {"sleeve_budgets": (("", Decimal("0.60")),)},
        {"sleeve_budgets": (("growth", Decimal("-0.01")),)},
        {"sleeve_budgets": (("growth", Decimal("NaN")),)},
        {"sleeve_budgets": (("growth", Decimal("0.59")),)},
    ],
)
def test_v2_spec_rejects_values_the_engine_cannot_honor(changes) -> None:
    with pytest.raises(ValueError):
        replace(DiversifiedRiskSpec(), **changes)
