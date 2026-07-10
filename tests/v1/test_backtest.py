from __future__ import annotations

from decimal import Decimal

from quant_trading.research.backtest import DailyEventBacktester


def test_backtest_uses_d_minus_one_data_for_d_open(bars) -> None:
    """At Jan 6 open, the strategy must select MSFT from Jan 5—not AAPL's Jan 6 close."""

    def choose_highest_last_close(history):
        latest_session = history["session"].max()
        latest = history[history["session"] == latest_session].set_index("symbol")
        selected = str(latest["close"].idxmax())
        return {selected: Decimal("1")}

    result = DailyEventBacktester().run(bars, choose_highest_last_close)
    jan_6 = next(
        session for session in result.weights_by_execution_session if session.date().isoformat() == "2026-01-06"
    )

    assert result.weights_by_execution_session[jan_6] == {"MSFT": Decimal("1")}
    assert result.equity_curve.loc[jan_6, "decision_session"].date().isoformat() == "2026-01-05"


def test_backtest_treats_valid_strategy_warmup_as_cash_not_an_error(bars) -> None:
    from quant_trading.strategy.benchmarks import momentum_shadow_weights

    result = DailyEventBacktester().run(
        bars,
        lambda history: momentum_shadow_weights(history, lookback=20, gross_exposure=Decimal("0.60")),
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
    ).run(bars, strategy)
    with_costs = DailyEventBacktester(
        slippage_bps=Decimal("5"),
        commission_per_share=Decimal("0.005"),
        commission_minimum=Decimal("1"),
    ).run(bars, strategy)

    assert with_costs.equity_curve.iloc[-1]["portfolio_value"] < frictionless.equity_curve.iloc[-1]["portfolio_value"]
    assert with_costs.equity_curve["transaction_costs"].sum() > 0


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
    ).run(bars, strategy)
    final_row = result.equity_curve.iloc[-1]

    assert final_row["gross_exposure"] > 0
    assert final_row["transaction_costs"] == 0
