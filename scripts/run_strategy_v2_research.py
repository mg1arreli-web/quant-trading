#!/usr/bin/env python3
"""Run the pruned Strategy V2.1 research package from a verified local catalog."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant_trading.config import Settings
from quant_trading.data.catalog import LocalDataCatalog
from quant_trading.errors import DataValidationError, InsufficientHistoryError
from quant_trading.research import backtest as backtest_module
from quant_trading.research.backtest import (
    BacktestResult,
    DailyEventBacktester,
    StrategyContext,
    StrategyDecision,
)
from quant_trading.strategy import benchmarks as benchmark_module
from quant_trading.strategy.benchmarks import equal_weight, momentum_shadow_weights
from quant_trading.strategy.v2 import (
    V2_UNIVERSE,
    DiversifiedRiskSpec,
    DiversifiedRiskStrategy,
    implementation_sha256,
    strategy_fingerprint,
    tradable_members,
    universe_fingerprint,
    universe_symbols,
    validate_decision_evidence,
    validate_decision_schedule,
)

DEFAULT_DATASET = "alpaca_daily_iex_all_eod"
DEFAULT_DATA_VERSION = "alpaca-iex-v2-25-2022-01-03-to-2026-07-20"
INITIAL_CAPITAL = 100000.0
BOOTSTRAP_BLOCK_SESSIONS = 20
BOOTSTRAP_DRAWS = 10_000
BOOTSTRAP_SEED = 20260720
LEGACY_SYMBOLS = ("AAPL", "AMZN", "GOOGL", "META", "MSFT", "NVDA", "TSLA")
REPORTING_BOUNDARIES = {
    "one_month": date(2026, 6, 20),
    "six_months": date(2026, 1, 20),
    "three_years": date(2023, 7, 20),
}
DIAGNOSTIC_INTERVALS = {
    "post_warmup_2022_2023": (date(2022, 7, 6), date(2023, 12, 29)),
    "calendar_2024": (date(2024, 1, 1), date(2024, 12, 31)),
    "stress_2025_2026": (date(2025, 1, 1), date(2026, 7, 20)),
    "baseline_max_drawdown": (date(2024, 12, 18), date(2025, 4, 30)),
    "momentum_reversal": (date(2025, 4, 2), date(2025, 4, 30)),
    "recent_relative_weakness": (date(2026, 5, 28), date(2026, 6, 25)),
}


class DailyEqualWeightStrategy:
    fingerprint = "daily-equal-weight-seven-v1"

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        del context
        return StrategyDecision.rebalance(
            equal_weight(list(LEGACY_SYMBOLS), Decimal("0.60")),
            reason_codes=("daily_rebalance", "equal_weight_v1"),
            strategy_fingerprint=self.fingerprint,
        )


class DailyMomentumStrategy:
    fingerprint = "daily-momentum-seven-20-v1"

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        history = context.history[context.history["symbol"].isin(LEGACY_SYMBOLS)]
        try:
            weights = momentum_shadow_weights(
                history,
                lookback=20,
                gross_exposure=Decimal("0.60"),
                max_single_name_weight=Decimal("0.20"),
            )
        except InsufficientHistoryError:
            return StrategyDecision.hold(
                reason_codes=("warmup", "momentum_v1"),
                strategy_fingerprint=self.fingerprint,
            )
        return StrategyDecision.rebalance(
            weights,
            reason_codes=("daily_rebalance", "momentum_v1"),
            strategy_fingerprint=self.fingerprint,
        )


class WeeklyBenchmarkStrategy:
    def __init__(self, symbol: str, cadence: str = "weekly") -> None:
        if cadence not in {"weekly", "monthly"}:
            raise ValueError("benchmark cadence must be weekly or monthly")
        self.symbol = symbol
        self.cadence = cadence
        self.fingerprint = f"{cadence}-{symbol.lower()}-60-v1"

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        previous = context.decision_session.isocalendar()
        current = context.execution_session.isocalendar()
        same_period = (
            (context.decision_session.year, context.decision_session.month)
            == (context.execution_session.year, context.execution_session.month)
            if self.cadence == "monthly"
            else (previous.year, previous.week) == (current.year, current.week)
        )
        if same_period:
            return StrategyDecision.hold(
                reason_codes=("scheduled_hold", f"{self.cadence}_cadence"),
                strategy_fingerprint=self.fingerprint,
            )
        return StrategyDecision.rebalance(
            {self.symbol: Decimal("0.60")},
            reason_codes=(f"{self.cadence}_rebalance", f"matched_{self.symbol.lower()}"),
            strategy_fingerprint=self.fingerprint,
        )


def _window_between(curve: pd.DataFrame, start: date, end: date | None = None) -> tuple[int, pd.DataFrame]:
    index_dates = pd.Index(curve.index.date)
    first_positions = [position for position, session in enumerate(index_dates) if session >= start]
    if not first_positions or first_positions[0] == 0:
        raise ValueError(f"no prior curve value before boundary {start.isoformat()}")
    first_position = first_positions[0]
    selected = curve.iloc[first_position:]
    if end is not None:
        selected = selected[pd.Index(selected.index.date) <= end]
    if selected.empty:
        raise ValueError(f"no curve values on or after boundary {start.isoformat()}")
    return first_position, selected


def _metrics_between(curve: pd.DataFrame, start: date, end: date | None = None) -> dict[str, Any]:
    first_position, selected = _window_between(curve, start, end)
    base_value = float(curve.iloc[first_position - 1]["portfolio_value"])

    values = selected["portfolio_value"].astype(float)
    daily_returns = curve["portfolio_value"].astype(float).pct_change().loc[selected.index].dropna()
    total_return = float(values.iloc[-1] / base_value - 1)
    sessions = len(selected)
    annualized_return = float((1 + total_return) ** (252 / sessions) - 1) if total_return > -1 else -1.0
    volatility = float(daily_returns.std(ddof=1) * math.sqrt(252)) if len(daily_returns) > 1 else 0.0
    sharpe = (
        float(daily_returns.mean() / daily_returns.std(ddof=1) * math.sqrt(252))
        if len(daily_returns) > 1 and daily_returns.std(ddof=1) > 0
        else 0.0
    )
    path = pd.concat([pd.Series([base_value]), values.reset_index(drop=True)], ignore_index=True)
    drawdown = path / path.cummax() - 1
    return {
        "annualized_return": annualized_return,
        "annualized_sharpe": sharpe,
        "annualized_volatility": volatility,
        "average_gross_exposure": float(selected["gross_exposure"].mean()),
        "base_session": curve.index[first_position - 1].date().isoformat(),
        "end_session": selected.index.max().date().isoformat(),
        "maximum_drawdown": float(drawdown.min()),
        "modeled_transaction_costs": float(selected["transaction_costs"].sum()),
        "sessions": sessions,
        "start_boundary": start.isoformat(),
        "start_session": selected.index.min().date().isoformat(),
        "total_return": total_return,
        "total_turnover": float(selected["turnover"].sum()),
    }


def _attribution_between(result: BacktestResult, start: date, end: date | None = None) -> dict[str, Any]:
    first_position, selected_curve = _window_between(result.equity_curve, start, end)
    base_value = Decimal(str(result.equity_curve.iloc[first_position - 1]["portfolio_value"]))
    selected = result.net_contributions.loc[selected_curve.index]
    symbol_dollars = {
        str(symbol): sum((Decimal(str(value)) for value in selected[symbol]), Decimal("0"))
        for symbol in selected.columns
    }
    member_by_symbol = {member.symbol: member for member in V2_UNIVERSE}
    sleeve_dollars: dict[str, Decimal] = {}
    for symbol, contribution in symbol_dollars.items():
        member = member_by_symbol[symbol]
        sleeve = member.sleeve or "benchmark_only"
        sleeve_dollars[sleeve] = sleeve_dollars.get(sleeve, Decimal("0")) + contribution
    symbol_returns = {symbol: float(value / base_value) for symbol, value in sorted(symbol_dollars.items())}
    sleeve_returns = {sleeve: float(value / base_value) for sleeve, value in sorted(sleeve_dollars.items())}
    total_return = float(selected_curve.iloc[-1]["portfolio_value"] / float(base_value) - 1)
    reconstructed = sum(symbol_returns.values())
    if not math.isclose(reconstructed, total_return, rel_tol=0, abs_tol=1e-10):
        raise ValueError("return attribution does not reconstruct the selected portfolio window")
    return {
        "per_sleeve_return_contribution": sleeve_returns,
        "per_symbol_return_contribution": symbol_returns,
        "reconstructed_total_return": reconstructed,
    }


def _relative_metrics_between(
    result: BacktestResult,
    benchmark: BacktestResult,
    start: date,
    end: date | None = None,
) -> dict[str, float]:
    first_position, selected = _window_between(result.equity_curve, start, end)
    benchmark_position, selected_benchmark = _window_between(benchmark.equity_curve, start, end)
    if not selected.index.equals(selected_benchmark.index):
        raise ValueError("strategy and benchmark windows do not share the same sessions")
    strategy_base = float(result.equity_curve.iloc[first_position - 1]["portfolio_value"])
    benchmark_base = float(benchmark.equity_curve.iloc[benchmark_position - 1]["portfolio_value"])
    strategy_path = selected["portfolio_value"].astype(float) / strategy_base
    benchmark_path = selected_benchmark["portfolio_value"].astype(float) / benchmark_base
    relative_path = strategy_path / benchmark_path
    relative_path = pd.concat([pd.Series([1.0]), relative_path.reset_index(drop=True)], ignore_index=True)
    relative_drawdown = relative_path / relative_path.cummax() - 1
    strategy_return = float(strategy_path.iloc[-1] - 1)
    benchmark_return = float(benchmark_path.iloc[-1] - 1)
    return {
        "active_return_difference": strategy_return - benchmark_return,
        "benchmark_total_return": benchmark_return,
        "maximum_relative_drawdown": float(relative_drawdown.min()),
        "relative_wealth_return": float(relative_path.iloc[-1] - 1),
    }


def _decision_diagnostics(
    result: BacktestResult,
    strategy: Any | None = None,
) -> dict[str, Any]:
    rebalances = [
        (session, decision)
        for session, decision in result.decisions_by_execution_session.items()
        if decision.action == "rebalance"
    ]
    target_gross = [sum(decision.weight_map().values(), Decimal("0")) for _, decision in rebalances]
    risk_off = sum("risk_off" in decision.reason_codes for _, decision in rebalances)
    inactive = sum(
        any(reason.startswith("inactive_sleeve:") for reason in decision.reason_codes)
        for _, decision in rebalances
    )
    diagnostics: dict[str, Any] = {
        "holds": sum(
            decision.action == "hold" for decision in result.decisions_by_execution_session.values()
        ),
        "inactive_sleeve_rebalances": inactive,
        "mean_target_gross_on_rebalance": float(sum(target_gross, Decimal("0")) / len(target_gross))
        if target_gross
        else 0.0,
        "rebalances": len(rebalances),
        "risk_off_rebalances": risk_off,
    }
    if not isinstance(strategy, DiversifiedRiskStrategy):
        return diagnostics

    spec = strategy.spec
    budget_by_sleeve = dict(spec.sleeve_budgets)
    member_by_symbol = {member.symbol: member for member in tradable_members(strategy.universe)}
    eligible_gross: list[Decimal] = []
    risk_state_limits: list[Decimal] = []
    active_budgets: list[Decimal] = []
    realized_gross: list[Decimal] = []
    unexplained_shortfalls = 0
    maximum_name_weight = Decimal("0")
    maximum_sleeve_overage = Decimal("0")
    for session, decision in rebalances:
        inactive_sleeves = {
            reason.partition(":")[2]
            for reason in decision.reason_codes
            if reason.startswith("inactive_sleeve:")
        }
        eligible = sum(
            (budget for sleeve, budget in spec.sleeve_budgets if sleeve not in inactive_sleeves),
            Decimal("0"),
        )
        scale = spec.risk_off_scale if "risk_off" in decision.reason_codes else Decimal("1")
        expected_target = eligible * scale
        actual_target = sum(decision.weight_map().values(), Decimal("0"))
        if abs(expected_target - actual_target) > Decimal("1e-18"):
            unexplained_shortfalls += 1
        eligible_gross.append(eligible)
        risk_state_limits.append(spec.max_gross_exposure * scale)
        active_budgets.append(expected_target)
        realized_gross.append(Decimal(str(result.equity_curve.loc[session, "gross_exposure"])))
        if decision.targets:
            maximum_name_weight = max(maximum_name_weight, *(weight for _, weight in decision.targets))
        weights = decision.weight_map()
        for sleeve, budget in budget_by_sleeve.items():
            actual = sum(
                (weight for symbol, weight in weights.items() if member_by_symbol[symbol].sleeve == sleeve),
                Decimal("0"),
            )
            maximum_sleeve_overage = max(maximum_sleeve_overage, actual - budget * scale)

    divisor = Decimal(len(rebalances)) if rebalances else Decimal("1")
    diagnostics.update(
        {
            "allocation_constraints_passed": maximum_name_weight <= spec.max_single_name_weight
            and maximum_sleeve_overage <= Decimal("1e-18")
            and unexplained_shortfalls == 0,
            "budget_gross": float(spec.max_gross_exposure),
            "maximum_observed_name_weight": float(maximum_name_weight),
            "maximum_sleeve_budget_overage": float(maximum_sleeve_overage),
            "mean_active_budget_after_risk_scale": float(sum(active_budgets, Decimal("0")) / divisor),
            "mean_realized_gross_on_rebalance": float(sum(realized_gross, Decimal("0")) / divisor),
            "mean_risk_state_gross_limit": float(sum(risk_state_limits, Decimal("0")) / divisor),
            "mean_trend_eligible_gross": float(sum(eligible_gross, Decimal("0")) / divisor),
            "unexplained_target_shortfall_count": unexplained_shortfalls,
        }
    )
    return diagnostics


def _decision_factor_evidence(result: BacktestResult) -> list[dict[str, Any]]:
    return [
        {
            "evidence": decision.evidence_map(),
            "execution_session": session.date().isoformat(),
            "reason_codes": list(decision.reason_codes),
            "target_weights": {symbol: str(weight) for symbol, weight in decision.targets},
        }
        for session, decision in result.decisions_by_execution_session.items()
        if decision.action == "rebalance"
    ]


def _strategy_cadence(strategy: Any) -> str:
    if isinstance(strategy, DiversifiedRiskStrategy):
        return strategy.spec.rebalance_cadence
    return str(getattr(strategy, "cadence", "weekly"))


def _daily_returns(curve: pd.DataFrame) -> pd.Series:
    values = curve["portfolio_value"].astype(float)
    previous = values.shift(1)
    previous.iloc[0] = INITIAL_CAPITAL
    return values / previous - 1


def research_runner_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def benchmark_implementation_sha256() -> str:
    return hashlib.sha256(Path(benchmark_module.__file__).read_bytes()).hexdigest()


def _paired_block_bootstrap(
    candidate: BacktestResult,
    comparator: BacktestResult,
    start: date,
    *,
    block_sessions: int = BOOTSTRAP_BLOCK_SESSIONS,
    draws: int = BOOTSTRAP_DRAWS,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    _, candidate_curve = _window_between(candidate.equity_curve, start)
    _, comparator_curve = _window_between(comparator.equity_curve, start)
    if not candidate_curve.index.equals(comparator_curve.index):
        raise ValueError("candidate and comparator bootstrap windows must share sessions")
    if block_sessions <= 0 or draws <= 0:
        raise ValueError("bootstrap block and draw counts must be positive")

    candidate_returns = _daily_returns(candidate.equity_curve).loc[candidate_curve.index].to_numpy(dtype=float)
    comparator_returns = _daily_returns(comparator.equity_curve).loc[comparator_curve.index].to_numpy(dtype=float)
    sessions = len(candidate_returns)
    blocks_per_draw = math.ceil(sessions / block_sessions)
    rng = np.random.default_rng(seed)
    differences = np.empty(draws, dtype=float)
    offsets = np.arange(block_sessions)
    for draw in range(draws):
        starts = rng.integers(0, sessions, size=blocks_per_draw)
        indices = ((starts[:, None] + offsets) % sessions).reshape(-1)[:sessions]
        candidate_total = np.prod(1 + candidate_returns[indices]) - 1
        comparator_total = np.prod(1 + comparator_returns[indices]) - 1
        differences[draw] = candidate_total - comparator_total

    observed = np.prod(1 + candidate_returns) - np.prod(1 + comparator_returns)
    lower, median, upper = np.quantile(differences, [0.025, 0.5, 0.975])
    return {
        "block_sessions": block_sessions,
        "draws": draws,
        "observed_total_return_difference": float(observed),
        "probability_difference_above_zero": float(np.mean(differences > 0)),
        "seed": seed,
        "sessions": sessions,
        "total_return_difference_95_interval": [float(lower), float(upper)],
        "total_return_difference_median": float(median),
    }


def _regime_decomposition(result: BacktestResult, comparator: BacktestResult, start: date) -> dict[str, Any]:
    states: dict[pd.Timestamp, str] = {}
    current_state = "warmup"
    for session, decision in result.decisions_by_execution_session.items():
        if "risk_on" in decision.reason_codes:
            current_state = "risk_on"
        elif "risk_off" in decision.reason_codes:
            current_state = "risk_off"
        states[session] = current_state

    strategy_returns = _daily_returns(result.equity_curve)
    comparator_returns = _daily_returns(comparator.equity_curve)
    _, selected_curve = _window_between(result.equity_curve, start)
    _, selected_comparator = _window_between(comparator.equity_curve, start)
    if not selected_curve.index.equals(selected_comparator.index):
        raise ValueError("strategy and regime comparator windows must share sessions")
    decomposition: dict[str, Any] = {}
    for state in sorted(set(states.values())):
        sessions = [
            session
            for session, observed_state in states.items()
            if observed_state == state and session in selected_curve.index
        ]
        if not sessions:
            continue
        state_strategy = strategy_returns.loc[sessions]
        state_comparator = comparator_returns.loc[sessions]
        volatility = state_strategy.std(ddof=1)
        decomposition[state] = {
            "active_return_difference": float(
                (1 + state_strategy).prod() - (1 + state_comparator).prod()
            ),
            "annualized_sharpe": float(state_strategy.mean() / volatility * math.sqrt(252))
            if len(state_strategy) > 1 and volatility > 0
            else 0.0,
            "sessions": len(sessions),
            "comparator_total_return": float((1 + state_comparator).prod() - 1),
            "strategy_total_return": float((1 + state_strategy).prod() - 1),
        }
    return {
        "end_session": selected_curve.index.max().date().isoformat(),
        "start_boundary": start.isoformat(),
        "start_session": selected_curve.index.min().date().isoformat(),
        "states": decomposition,
    }


def _run(
    bars: pd.DataFrame,
    strategy: Any,
    settings: Settings,
    *,
    zero_cost: bool = False,
) -> BacktestResult:
    is_canonical_v2 = type(strategy) is DiversifiedRiskStrategy
    if isinstance(strategy, DiversifiedRiskStrategy) and not is_canonical_v2:
        raise DataValidationError("research runner requires the exact canonical V2 strategy implementation")
    backtester = DailyEventBacktester(
        slippage_bps=Decimal("0") if zero_cost else settings.slippage_bps,
        commission_per_share=Decimal("0") if zero_cost else settings.commission_per_share,
        commission_minimum=Decimal("0") if zero_cost else settings.commission_minimum,
    )
    fingerprint = (
        strategy_fingerprint(strategy.spec, strategy.universe)
        if is_canonical_v2
        else strategy.fingerprint
    )
    result = backtester.run(
        bars,
        strategy,
        expected_symbols=universe_symbols(),
        expected_strategy_fingerprint=fingerprint,
    )
    if is_canonical_v2:
        sessions = tuple(pd.Timestamp(session) for session in sorted(bars["session"].unique()))
        decision_sessions = {execution: sessions[index - 1] for index, execution in enumerate(sessions) if index > 0}
        for execution_session, decision in result.decisions_by_execution_session.items():
            validate_decision_schedule(decision, strategy.spec, decision_sessions[execution_session], execution_session)
            if decision.action == "rebalance":
                validate_decision_evidence(decision, strategy.spec, strategy.universe)
    return result


def run_research(dataset: str, data_version: str) -> dict[str, Any]:
    settings = Settings()
    entry, bars, _ = LocalDataCatalog(settings.data_path).read_verified_version(
        dataset=dataset,
        data_version=data_version,
    )
    if tuple(entry.expected_symbols) != universe_symbols():
        raise ValueError("catalog universe does not match frozen V2 registry")

    base_spec = DiversifiedRiskSpec()
    weekly_risk_spec = replace(
        base_spec,
        strategy_id="diversified-risk-v2",
        rebalance_cadence="weekly",
        use_trend=False,
        use_inverse_volatility=True,
        use_risk_state=True,
    )
    fixed_57_budgets = tuple(
        (sleeve, budget * Decimal("0.95")) for sleeve, budget in base_spec.sleeve_budgets
    )
    # Pruned V2.1 package: reject binary-trend ablations, keep matched monthly controls,
    # and retain the frozen weekly V2.0 candidate only as a cadence sensitivity sibling.
    strategies: dict[str, Any] = {
        "daily_equal_weight_v1": DailyEqualWeightStrategy(),
        "daily_momentum_v1": DailyMomentumStrategy(),
        "diversified_risk_v2_1": DiversifiedRiskStrategy(base_spec),
        "diversified_risk_v2_weekly": DiversifiedRiskStrategy(weekly_risk_spec),
        "diversified_passive_monthly": DiversifiedRiskStrategy(
            replace(
                base_spec,
                strategy_id="diversified-passive-monthly",
                use_trend=False,
                use_inverse_volatility=False,
                use_risk_state=False,
            )
        ),
        "diversified_passive_weekly": DiversifiedRiskStrategy(
            replace(
                weekly_risk_spec,
                strategy_id="diversified-passive-weekly",
                use_trend=False,
                use_inverse_volatility=False,
                use_risk_state=False,
            )
        ),
        "inverse_volatility_60_monthly": DiversifiedRiskStrategy(
            replace(
                base_spec,
                strategy_id="inverse-volatility-60-monthly",
                use_trend=False,
                use_inverse_volatility=True,
                use_risk_state=False,
            )
        ),
        "inverse_volatility_60_weekly": DiversifiedRiskStrategy(
            replace(
                weekly_risk_spec,
                strategy_id="inverse-volatility-60-weekly",
                use_trend=False,
                use_inverse_volatility=True,
                use_risk_state=False,
            )
        ),
        "inverse_volatility_fixed_57_monthly": DiversifiedRiskStrategy(
            replace(
                base_spec,
                strategy_id="inverse-volatility-fixed-57-monthly",
                max_gross_exposure=Decimal("0.57"),
                sleeve_budgets=fixed_57_budgets,
                use_trend=False,
                use_inverse_volatility=True,
                use_risk_state=False,
            )
        ),
        "inverse_volatility_fixed_57_weekly": DiversifiedRiskStrategy(
            replace(
                weekly_risk_spec,
                strategy_id="inverse-volatility-fixed-57-weekly",
                max_gross_exposure=Decimal("0.57"),
                sleeve_budgets=fixed_57_budgets,
                use_trend=False,
                use_inverse_volatility=True,
                use_risk_state=False,
            )
        ),
        "spy_60_weekly": WeeklyBenchmarkStrategy("SPY"),
        "spy_60_monthly": WeeklyBenchmarkStrategy("SPY", cadence="monthly"),
    }

    raw_results = {name: _run(bars, strategy, settings) for name, strategy in strategies.items()}
    strategy_results: dict[str, Any] = {}
    for name, strategy in strategies.items():
        result = raw_results[name]
        matched_spy_result = raw_results[f"spy_60_{_strategy_cadence(strategy)}"]
        diagnostic_intervals: dict[str, Any] = {}
        for interval_name, (start, end) in DIAGNOSTIC_INTERVALS.items():
            metrics = _metrics_between(result.equity_curve, start, end)
            metrics.update(_attribution_between(result, start, end))
            metrics["relative_to_spy_60"] = _relative_metrics_between(result, matched_spy_result, start, end)
            diagnostic_intervals[interval_name] = metrics
        reporting_horizons: dict[str, Any] = {}
        for horizon, boundary in REPORTING_BOUNDARIES.items():
            metrics = _metrics_between(result.equity_curve, boundary)
            metrics.update(_attribution_between(result, boundary))
            metrics["relative_to_spy_60"] = _relative_metrics_between(result, matched_spy_result, boundary)
            reporting_horizons[horizon] = metrics
        strategy_results[name] = {
            "decision_diagnostics": _decision_diagnostics(result, strategy),
            "diagnostic_intervals": diagnostic_intervals,
            "reporting_horizons": reporting_horizons,
            "strategy_fingerprint": strategy_fingerprint(strategy.spec, strategy.universe)
            if isinstance(strategy, DiversifiedRiskStrategy)
            else strategy.fingerprint,
        }
        if name in {"diversified_risk_v2_1", "diversified_risk_v2_weekly"}:
            strategy_results[name]["scheduled_decision_factor_evidence"] = _decision_factor_evidence(result)

    zero_cost = _run(bars, strategies["diversified_risk_v2_1"], settings, zero_cost=True)
    zero_cost_weekly = _run(bars, strategies["diversified_risk_v2_weekly"], settings, zero_cost=True)
    zero_cost_intervals: dict[str, Any] = {}
    for interval_name, (start, end) in DIAGNOSTIC_INTERVALS.items():
        metrics = _metrics_between(zero_cost.equity_curve, start, end)
        metrics.update(_attribution_between(zero_cost, start, end))
        zero_cost_intervals[interval_name] = metrics
    zero_cost_horizons: dict[str, Any] = {}
    for horizon, boundary in REPORTING_BOUNDARIES.items():
        metrics = _metrics_between(zero_cost.equity_curve, boundary)
        metrics.update(_attribution_between(zero_cost, boundary))
        zero_cost_horizons[horizon] = metrics
    strategy_results["diversified_risk_v2_1_zero_cost"] = {
        "decision_diagnostics": _decision_diagnostics(zero_cost, strategies["diversified_risk_v2_1"]),
        "diagnostic_intervals": zero_cost_intervals,
        "reporting_horizons": zero_cost_horizons,
        "strategy_fingerprint": strategy_fingerprint(base_spec, strategies["diversified_risk_v2_1"].universe),
    }
    weekly_zero_cost_intervals = {
        interval_name: _metrics_between(zero_cost_weekly.equity_curve, start, end)
        for interval_name, (start, end) in DIAGNOSTIC_INTERVALS.items()
    }
    weekly_zero_cost_horizons = {
        horizon: _metrics_between(zero_cost_weekly.equity_curve, boundary)
        for horizon, boundary in REPORTING_BOUNDARIES.items()
    }
    strategy_results["diversified_risk_v2_weekly_zero_cost"] = {
        "decision_diagnostics": _decision_diagnostics(zero_cost_weekly, strategies["diversified_risk_v2_weekly"]),
        "diagnostic_intervals": weekly_zero_cost_intervals,
        "reporting_horizons": weekly_zero_cost_horizons,
        "strategy_fingerprint": strategy_fingerprint(
            strategies["diversified_risk_v2_weekly"].spec,
            strategies["diversified_risk_v2_weekly"].universe,
        ),
    }

    candidate_three_year = strategy_results["diversified_risk_v2_1"]["reporting_horizons"]["three_years"]
    momentum_three_year = strategy_results["daily_momentum_v1"]["reporting_horizons"]["three_years"]
    passive_three_year = strategy_results["diversified_passive_monthly"]["reporting_horizons"]["three_years"]
    turnover_reduction = 1 - candidate_three_year["total_turnover"] / momentum_three_year["total_turnover"]
    allocation_passed = strategy_results["diversified_risk_v2_1"]["decision_diagnostics"][
        "allocation_constraints_passed"
    ]
    cost_reduction_passed = (
        candidate_three_year["modeled_transaction_costs"] < momentum_three_year["modeled_transaction_costs"]
    )
    turnover_cap_passed = candidate_three_year["total_turnover"] <= 3.0
    turnover_reduction_passed = turnover_reduction >= 0.70
    sharpe_screen_passed = (
        candidate_three_year["annualized_sharpe"] >= passive_three_year["annualized_sharpe"] - 0.10
    )
    drawdown_screen_passed = (
        abs(candidate_three_year["maximum_drawdown"]) <= 0.8 * abs(passive_three_year["maximum_drawdown"])
    )
    diagnostic_returns_positive = all(
        strategy_results["diversified_risk_v2_1"]["diagnostic_intervals"][interval]["total_return"] > 0
        for interval in ("post_warmup_2022_2023", "calendar_2024", "stress_2025_2026")
    )
    ready_for_forward_shadow = all(
        (
            allocation_passed,
            cost_reduction_passed,
            turnover_cap_passed,
            turnover_reduction_passed,
            sharpe_screen_passed,
            drawdown_screen_passed,
            diagnostic_returns_positive,
        )
    )
    promotion_assessment = {
        "allocation_constraints_passed": allocation_passed,
        "candidate": "diversified_risk_v2_1",
        "diagnostic_interval_returns_positive": diagnostic_returns_positive,
        "drawdown_formula": "abs(candidate_dd) <= 0.8 * abs(passive_dd)",
        "drawdown_screen_passed": drawdown_screen_passed,
        "historically_selected_on_same_sample": True,
        "matched_passive_control": "diversified_passive_monthly",
        "modeled_costs_below_daily_momentum": cost_reduction_passed,
        "promote_beyond_research": False,
        "ready_for_forward_shadow": ready_for_forward_shadow,
        "requires_forward_evidence": True,
        "sharpe_formula": "candidate_sharpe >= passive_sharpe - 0.10",
        "sharpe_screen_passed": sharpe_screen_passed,
        "strategy_id": base_spec.strategy_id,
        "turnover_at_most_3x": turnover_cap_passed,
        "turnover_reduction": turnover_reduction,
        "turnover_reduction_at_least_70_percent": turnover_reduction_passed,
    }

    return {
        "backtest_engine_sha256": hashlib.sha256(Path(backtest_module.__file__).read_bytes()).hexdigest(),
        "benchmark_implementation_sha256": benchmark_implementation_sha256(),
        "catalog": {
            "canonical_bar_sha256": entry.sha256,
            "data_version": entry.data_version,
            "dataset": entry.dataset,
            "first_session": entry.first_session.isoformat(),
            "last_session": entry.last_session.isoformat(),
            "parquet_sha256": entry.parquet_sha256,
            "rows": entry.row_count,
            "symbols": list(entry.expected_symbols),
        },
        "cost_model": {
            "cash_return": "0",
            "commission_minimum": str(settings.commission_minimum),
            "commission_per_share": str(settings.commission_per_share),
            "initial_capital": str(INITIAL_CAPITAL),
            "slippage_bps": str(settings.slippage_bps),
        },
        "cadence_sensitivity": {
            "monthly_candidate": "diversified_risk_v2_1",
            "weekly_sibling": "diversified_risk_v2_weekly",
            "monthly_matched_controls": [
                "diversified_passive_monthly",
                "inverse_volatility_fixed_57_monthly",
                "inverse_volatility_60_monthly",
                "spy_60_monthly",
            ],
            "candidate_monthly_vs_weekly_bootstrap": _paired_block_bootstrap(
                raw_results["diversified_risk_v2_1"],
                raw_results["diversified_risk_v2_weekly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
            "monthly_vs_passive_bootstrap": _paired_block_bootstrap(
                raw_results["diversified_risk_v2_1"],
                raw_results["diversified_passive_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
            "monthly_vs_fixed_57_bootstrap": _paired_block_bootstrap(
                raw_results["diversified_risk_v2_1"],
                raw_results["inverse_volatility_fixed_57_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
        },
        "historical_uncertainty": {
            "candidate_vs_diversified_passive": _paired_block_bootstrap(
                raw_results["diversified_risk_v2_1"],
                raw_results["diversified_passive_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
            "candidate_vs_fixed_57_inverse_volatility": _paired_block_bootstrap(
                raw_results["diversified_risk_v2_1"],
                raw_results["inverse_volatility_fixed_57_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
            "candidate_vs_inverse_volatility_60": _paired_block_bootstrap(
                raw_results["diversified_risk_v2_1"],
                raw_results["inverse_volatility_60_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
            "candidate_vs_spy_60": _paired_block_bootstrap(
                raw_results["diversified_risk_v2_1"],
                raw_results["spy_60_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
        },
        "promotion_assessment": promotion_assessment,
        "research_runner_sha256": research_runner_sha256(),
        "regime_decomposition": {
            "relative_to_fixed_57_inverse_volatility": _regime_decomposition(
                raw_results["diversified_risk_v2_1"],
                raw_results["inverse_volatility_fixed_57_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
            "relative_to_spy_60": _regime_decomposition(
                raw_results["diversified_risk_v2_1"],
                raw_results["spy_60_monthly"],
                REPORTING_BOUNDARIES["three_years"],
            ),
        },
        "strategy_implementation_sha256": implementation_sha256(),
        "strategies": strategy_results,
        "universe_sha256": universe_fingerprint(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--data-version", default=DEFAULT_DATA_VERSION)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    payload = run_research(args.dataset, args.data_version)
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.output is None:
        print(rendered, end="")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(rendered.encode()).hexdigest()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
