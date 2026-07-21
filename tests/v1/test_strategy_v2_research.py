from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from quant_trading.config import Settings
from quant_trading.errors import DataValidationError
from quant_trading.research.backtest import BacktestResult, StrategyContext, StrategyDecision
from quant_trading.strategy.v2 import DiversifiedRiskStrategy, universe_symbols
from scripts.run_strategy_v2_research import (
    WeeklyBenchmarkStrategy,
    _metrics_between,
    _paired_block_bootstrap,
    _run,
    benchmark_implementation_sha256,
    research_runner_sha256,
)


def test_monthly_spy_comparator_uses_calendar_month_boundaries() -> None:
    strategy = WeeklyBenchmarkStrategy("SPY", cadence="monthly")

    hold = strategy(
        StrategyContext(
            history=pd.DataFrame(),
            decision_session=pd.Timestamp("2024-12-27", tz="UTC"),
            execution_session=pd.Timestamp("2024-12-30", tz="UTC"),
        )
    )
    rebalance = strategy(
        StrategyContext(
            history=pd.DataFrame(),
            decision_session=pd.Timestamp("2024-12-31", tz="UTC"),
            execution_session=pd.Timestamp("2025-01-02", tz="UTC"),
        )
    )

    assert hold.action == "hold"
    assert hold.reason_codes == ("scheduled_hold", "monthly_cadence")
    assert rebalance.action == "rebalance"
    assert rebalance.reason_codes == ("monthly_rebalance", "matched_spy")


def test_metrics_include_a_session_date_boundary_and_use_its_prior_close() -> None:
    index = pd.to_datetime(["2026-01-19", "2026-01-20", "2026-01-21"], utc=True)
    curve = pd.DataFrame(
        {
            "portfolio_value": [100.0, 110.0, 121.0],
            "gross_exposure": [0.6, 0.6, 0.6],
            "transaction_costs": [0.0, 1.0, 2.0],
            "turnover": [0.0, 0.1, 0.2],
        },
        index=index,
    )

    metrics = _metrics_between(curve, date(2026, 1, 20))

    assert metrics["base_session"] == "2026-01-19"
    assert metrics["start_session"] == "2026-01-20"
    assert metrics["sessions"] == 2
    assert metrics["total_return"] == pytest.approx(0.21)
    assert metrics["modeled_transaction_costs"] == 3.0
    assert metrics["total_turnover"] == pytest.approx(0.3)


def test_metrics_use_the_prior_session_for_a_non_session_boundary() -> None:
    index = pd.to_datetime(["2026-06-18", "2026-06-22"], utc=True)
    curve = pd.DataFrame(
        {
            "portfolio_value": [100.0, 105.0],
            "gross_exposure": [0.6, 0.6],
            "transaction_costs": [0.0, 0.0],
            "turnover": [0.0, 0.0],
        },
        index=index,
    )

    metrics = _metrics_between(curve, date(2026, 6, 20))

    assert metrics["base_session"] == "2026-06-18"
    assert metrics["start_session"] == "2026-06-22"
    assert metrics["total_return"] == pytest.approx(0.05)


def test_research_runner_recomputes_v2_fingerprint() -> None:
    rows = []
    for session in pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True):
        for symbol in universe_symbols():
            rows.append(
                {
                    "session": session,
                    "symbol": symbol,
                    "open": 100.0,
                    "close": 100.0,
                    "volume": 1_000_000,
                    "available_at": session + pd.Timedelta(hours=21),
                }
            )
    bars = pd.DataFrame(rows)
    strategy = DiversifiedRiskStrategy()
    strategy.fingerprint = "forged"

    with pytest.raises(DataValidationError, match="fingerprint does not match"):
        _run(bars, strategy, Settings())


def test_research_runner_rejects_v2_subclass_implementation_forgery() -> None:
    rows = []
    for session in pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True):
        for symbol in universe_symbols():
            rows.append(
                {
                    "session": session,
                    "symbol": symbol,
                    "open": 100.0,
                    "close": 100.0,
                    "volume": 1_000_000,
                    "available_at": session + pd.Timedelta(hours=21),
                }
            )
    bars = pd.DataFrame(rows)

    class ForgedEvidenceStrategy(DiversifiedRiskStrategy):
        def __call__(self, context):
            del context
            return StrategyDecision.rebalance(
                {},
                reason_codes=("weekly_rebalance", "risk_on"),
                strategy_fingerprint=self.fingerprint,
                evidence={"target_gross": "0.01"},
            )

    with pytest.raises(DataValidationError, match="exact canonical V2 strategy implementation"):
        _run(bars, ForgedEvidenceStrategy(), Settings())


def test_research_runner_hash_binds_the_generator_source() -> None:
    runner = Path(__file__).parents[2] / "scripts" / "run_strategy_v2_research.py"

    assert research_runner_sha256() == hashlib.sha256(runner.read_bytes()).hexdigest()


def test_research_artifact_binds_the_benchmark_implementation() -> None:
    benchmark = Path(__file__).parents[2] / "src" / "quant_trading" / "strategy" / "benchmarks.py"

    assert benchmark_implementation_sha256() == hashlib.sha256(benchmark.read_bytes()).hexdigest()


def test_metrics_reject_a_boundary_without_a_prior_curve_value() -> None:
    index = pd.to_datetime(["2026-01-20", "2026-01-21"], utc=True)
    curve = pd.DataFrame(
        {
            "portfolio_value": [Decimal("100"), Decimal("101")],
            "gross_exposure": [0.6, 0.6],
            "transaction_costs": [0.0, 0.0],
            "turnover": [0.0, 0.0],
        },
        index=index,
    )

    with pytest.raises(ValueError, match="no prior curve value"):
        _metrics_between(curve, date(2026, 1, 20))


def test_paired_block_bootstrap_is_deterministic_and_paired() -> None:
    index = pd.to_datetime(
        ["2026-01-19", "2026-01-20", "2026-01-21", "2026-01-22", "2026-01-23"],
        utc=True,
    )

    def result(values: list[float]) -> BacktestResult:
        curve = pd.DataFrame(
            {
                "portfolio_value": values,
                "gross_exposure": [0.6] * len(values),
                "transaction_costs": [0.0] * len(values),
                "turnover": [0.0] * len(values),
            },
            index=index,
        )
        return BacktestResult(curve, {}, {}, pd.DataFrame(index=index))

    candidate = result([100.0, 102.0, 101.0, 104.0, 106.0])
    comparator = result([100.0, 101.0, 100.0, 102.0, 103.0])
    first = _paired_block_bootstrap(
        candidate,
        comparator,
        date(2026, 1, 20),
        block_sessions=2,
        draws=100,
        seed=7,
    )
    second = _paired_block_bootstrap(
        candidate,
        comparator,
        date(2026, 1, 20),
        block_sessions=2,
        draws=100,
        seed=7,
    )

    assert first == second
    assert first["sessions"] == 4
    assert first["observed_total_return_difference"] == pytest.approx(0.03)


@pytest.mark.parametrize(("block_sessions", "draws"), [(0, 10), (2, 0)])
def test_paired_block_bootstrap_rejects_non_positive_configuration(block_sessions, draws) -> None:
    index = pd.to_datetime(["2026-01-19", "2026-01-20"], utc=True)
    curve = pd.DataFrame({"portfolio_value": [100.0, 101.0]}, index=index)
    result = BacktestResult(curve, {}, {}, pd.DataFrame(index=index))

    with pytest.raises(ValueError, match="must be positive"):
        _paired_block_bootstrap(
            result,
            result,
            date(2026, 1, 20),
            block_sessions=block_sessions,
            draws=draws,
        )
