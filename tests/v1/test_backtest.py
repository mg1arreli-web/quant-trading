from __future__ import annotations

from decimal import Decimal

import pandas as pd
import pytest

from quant_trading.errors import DataValidationError
from quant_trading.research.backtest import DailyEventBacktester

EXPECTED_SYMBOLS = ("AAPL", "MSFT")


def test_backtest_uses_d_minus_one_data_for_d_open(bars) -> None:
    """At Jan 6 open, the strategy must select MSFT from Jan 5—not AAPL's Jan 6 close."""

    def choose_highest_last_close(history):
        latest_session = history["session"].max()
        latest = history[history["session"] == latest_session].set_index("symbol")
        selected = str(latest["close"].idxmax())
        return {selected: Decimal("0.60")}

    result = DailyEventBacktester().run(bars, choose_highest_last_close, expected_symbols=EXPECTED_SYMBOLS)
    jan_6 = next(
        session for session in result.weights_by_execution_session if session.date().isoformat() == "2026-01-06"
    )

    assert result.weights_by_execution_session[jan_6] == {"MSFT": Decimal("0.60")}
    assert result.equity_curve.loc[jan_6, "decision_session"].date().isoformat() == "2026-01-05"
    assert result.equity_curve.loc[jan_6, "execution_timestamp"] == pd.Timestamp("2026-01-06T14:30:00Z")


def test_backtest_treats_valid_strategy_warmup_as_cash_not_an_error(bars) -> None:
    from quant_trading.strategy.benchmarks import momentum_shadow_weights

    result = DailyEventBacktester().run(
        bars,
        lambda history: momentum_shadow_weights(history, lookback=20, gross_exposure=Decimal("0.60")),
        expected_symbols=EXPECTED_SYMBOLS,
    )

    assert all(weights == {} for weights in result.weights_by_execution_session.values())
    assert (result.equity_curve["portfolio_value"] == 100000.0).all()


def test_transaction_costs_reduce_backtest_value(bars) -> None:
    def strategy(_):
        return {"AAPL": Decimal("0.60")}

    frictionless = DailyEventBacktester(
        slippage_bps=Decimal("0"),
        commission_per_share=Decimal("0"),
        commission_minimum=Decimal("0"),
    ).run(bars, strategy, expected_symbols=EXPECTED_SYMBOLS)
    with_costs = DailyEventBacktester(
        slippage_bps=Decimal("5"),
        commission_per_share=Decimal("0.005"),
        commission_minimum=Decimal("1"),
    ).run(bars, strategy, expected_symbols=EXPECTED_SYMBOLS)

    assert with_costs.equity_curve.iloc[-1]["portfolio_value"] < frictionless.equity_curve.iloc[-1]["portfolio_value"]
    assert with_costs.equity_curve["transaction_costs"].sum() > 0
    assert with_costs.equity_curve["turnover"].sum() > 0


def test_warmup_after_positions_exist_does_not_liquidate_holdings(bars) -> None:
    from quant_trading.errors import InsufficientHistoryError

    calls = 0

    def strategy(_):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"AAPL": Decimal("0.60")}
        raise InsufficientHistoryError("simulated temporary warmup")

    result = DailyEventBacktester(
        slippage_bps=Decimal("0"),
        commission_per_share=Decimal("0"),
        commission_minimum=Decimal("0"),
    ).run(bars, strategy, expected_symbols=EXPECTED_SYMBOLS)
    final_row = result.equity_curve.iloc[-1]

    assert final_row["gross_exposure"] > 0
    assert final_row["transaction_costs"] == 0


def test_backtest_rejects_full_investment_when_costs_require_borrowing(bars) -> None:
    with pytest.raises(DataValidationError, match="implicit borrowing"):
        DailyEventBacktester().run(
            bars,
            lambda _: {"AAPL": Decimal("1")},
            expected_symbols=EXPECTED_SYMBOLS,
        )


def test_backtest_reports_cost_adjusted_gross_exposure(bars) -> None:
    result = DailyEventBacktester().run(
        bars,
        lambda _: {"AAPL": Decimal("0.60")},
        expected_symbols=EXPECTED_SYMBOLS,
    )
    first_row = result.equity_curve.iloc[0]

    assert first_row["target_gross_exposure"] == 0.60
    assert first_row["gross_exposure"] > first_row["target_gross_exposure"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"initial_capital": Decimal("0")},
        {"commission_per_share": Decimal("-0.01")},
        {"slippage_bps": Decimal("10000")},
    ],
)
def test_backtester_rejects_invalid_cost_configuration(kwargs) -> None:
    with pytest.raises(ValueError):
        DailyEventBacktester(**kwargs)


@pytest.mark.parametrize("invalid_session", ["2026-01-01", "2026-01-03"])
def test_backtest_rejects_holiday_and_weekend_sessions(bars, invalid_session) -> None:
    invalid = bars.copy()
    first_session = invalid["session"] == "2026-01-02"
    invalid.loc[first_session, "session"] = invalid_session
    invalid.loc[first_session, "available_at"] = pd.Timestamp(invalid_session, tz="UTC") + pd.Timedelta(hours=21)

    with pytest.raises(DataValidationError, match="non-XNYS sessions"):
        DailyEventBacktester().run(invalid, lambda _: {}, expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_rejects_missing_xnys_session(bars) -> None:
    gapped = bars[bars["session"] != "2026-01-05"]

    with pytest.raises(DataValidationError, match="missing XNYS sessions.*2026-01-05"):
        DailyEventBacktester().run(gapped, lambda _: {}, expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_requires_complete_cross_section_for_every_session(bars) -> None:
    incomplete = bars[~((bars["session"] == "2026-01-05") & (bars["symbol"] == "MSFT"))]

    with pytest.raises(DataValidationError, match="incomplete sessions.*2026-01-05.*MSFT"):
        DailyEventBacktester().run(incomplete, lambda _: {}, expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_rejects_symbols_outside_fixed_expected_universe(bars) -> None:
    with pytest.raises(DataValidationError, match="unexpected symbols.*MSFT"):
        DailyEventBacktester().run(bars, lambda _: {}, expected_symbols=("AAPL",))


def test_backtest_requires_explicit_expected_universe(bars) -> None:
    with pytest.raises(DataValidationError, match="expected_symbols is required"):
        DailyEventBacktester().run(bars, lambda _: {})


@pytest.mark.parametrize(
    ("weight", "message"),
    [
        pytest.param(Decimal("-0.01"), "negative weight", id="negative"),
        pytest.param(Decimal("NaN"), "non-finite weight", id="nan"),
        pytest.param(Decimal("Infinity"), "non-finite weight", id="positive-infinity"),
        pytest.param(Decimal("-Infinity"), "non-finite weight", id="negative-infinity"),
    ],
)
def test_backtest_rejects_negative_and_non_finite_strategy_weights(bars, weight, message) -> None:
    with pytest.raises(DataValidationError, match=message):
        DailyEventBacktester().run(
            bars,
            lambda _: {"AAPL": weight},
            expected_symbols=EXPECTED_SYMBOLS,
        )
