from __future__ import annotations

from decimal import Decimal

import pandas as pd
import pytest

from quant_trading.errors import DataValidationError, FutureDataError
from quant_trading.research.backtest import (
    DailyEventBacktester,
    StrategyDecision,
    _decimal_reconstruction_matches,
)

EXPECTED_SYMBOLS = ("AAPL", "MSFT")


def rebalance(weights, *, fingerprint: str = "test-strategy") -> StrategyDecision:
    return StrategyDecision.rebalance(
        weights,
        reason_codes=("test_rebalance",),
        strategy_fingerprint=fingerprint,
    )


def hold(*, fingerprint: str = "test-strategy") -> StrategyDecision:
    return StrategyDecision.hold(
        reason_codes=("test_hold",),
        strategy_fingerprint=fingerprint,
    )


def test_backtest_uses_d_minus_one_data_for_d_open(bars) -> None:
    """At Jan 6 open, the strategy must select MSFT from Jan 5—not AAPL's Jan 6 close."""

    def choose_highest_last_close(context):
        history = context.history
        latest_session = history["session"].max()
        latest = history[history["session"] == latest_session].set_index("symbol")
        selected = str(latest["close"].idxmax())
        return rebalance({selected: Decimal("0.60")})

    result = DailyEventBacktester().run(bars, choose_highest_last_close, expected_symbols=EXPECTED_SYMBOLS)
    jan_6 = next(
        session for session in result.weights_by_execution_session if session.date().isoformat() == "2026-01-06"
    )

    assert result.weights_by_execution_session[jan_6] == {"MSFT": Decimal("0.60")}
    assert result.equity_curve.loc[jan_6, "decision_session"].date().isoformat() == "2026-01-05"
    assert result.equity_curve.loc[jan_6, "execution_timestamp"] == pd.Timestamp("2026-01-06T14:30:00Z")


def test_backtest_treats_valid_strategy_warmup_as_cash_not_an_error(bars) -> None:
    result = DailyEventBacktester().run(
        bars,
        lambda _: hold(),
        expected_symbols=EXPECTED_SYMBOLS,
    )

    assert all(weights == {} for weights in result.weights_by_execution_session.values())
    assert all(decision.action == "hold" for decision in result.decisions_by_execution_session.values())
    assert (result.equity_curve["portfolio_value"] == 100000.0).all()


def test_transaction_costs_reduce_backtest_value(bars) -> None:
    def strategy(_):
        return rebalance({"AAPL": Decimal("0.60")})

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

    previous_value = Decimal("100000")
    for session, row in with_costs.equity_curve.iterrows():
        daily_change = Decimal(str(row["portfolio_value"])) - previous_value
        reconstructed = sum(with_costs.net_contributions.loc[session], Decimal("0"))
        assert float(reconstructed) == pytest.approx(float(daily_change), abs=1e-8)
        previous_value = Decimal(str(row["portfolio_value"]))


def test_decimal_reconstruction_tolerance_only_accepts_roundoff() -> None:
    actual = Decimal("-352.57147070932924433638386")

    assert _decimal_reconstruction_matches(
        Decimal("-352.5714707093292443363838680"),
        actual,
    )
    assert not _decimal_reconstruction_matches(actual + Decimal("0.00000001"), actual)


def test_explicit_hold_after_positions_exist_does_not_liquidate_holdings(bars) -> None:
    calls = 0

    def strategy(_):
        nonlocal calls
        calls += 1
        if calls == 1:
            return rebalance({"AAPL": Decimal("0.60")})
        return hold()

    result = DailyEventBacktester(
        slippage_bps=Decimal("0"),
        commission_per_share=Decimal("0"),
        commission_minimum=Decimal("0"),
    ).run(bars, strategy, expected_symbols=EXPECTED_SYMBOLS)
    final_row = result.equity_curve.iloc[-1]

    assert final_row["gross_exposure"] > 0
    assert final_row["transaction_costs"] == 0


def test_explicit_empty_rebalance_liquidates_existing_holdings(bars) -> None:
    calls = 0

    def strategy(_):
        nonlocal calls
        calls += 1
        if calls == 1:
            return rebalance({"AAPL": Decimal("0.60")})
        return rebalance({})

    result = DailyEventBacktester(
        slippage_bps=Decimal("0"),
        commission_per_share=Decimal("0"),
        commission_minimum=Decimal("0"),
    ).run(bars, strategy, expected_symbols=EXPECTED_SYMBOLS)

    assert result.equity_curve.iloc[-1]["gross_exposure"] == 0
    assert result.equity_curve.iloc[1]["turnover"] > 0


def test_backtest_rejects_full_investment_when_costs_require_borrowing(bars) -> None:
    with pytest.raises(DataValidationError, match="implicit borrowing"):
        DailyEventBacktester().run(
            bars,
            lambda _: rebalance({"AAPL": Decimal("1")}),
            expected_symbols=EXPECTED_SYMBOLS,
        )


def test_backtest_reports_cost_adjusted_gross_exposure(bars) -> None:
    result = DailyEventBacktester().run(
        bars,
        lambda _: rebalance({"AAPL": Decimal("0.60")}),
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
        DailyEventBacktester().run(invalid, lambda _: hold(), expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_rejects_missing_xnys_session(bars) -> None:
    gapped = bars[bars["session"] != "2026-01-05"]

    with pytest.raises(DataValidationError, match="missing XNYS sessions.*2026-01-05"):
        DailyEventBacktester().run(gapped, lambda _: hold(), expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_requires_complete_cross_section_for_every_session(bars) -> None:
    incomplete = bars[~((bars["session"] == "2026-01-05") & (bars["symbol"] == "MSFT"))]

    with pytest.raises(DataValidationError, match="incomplete sessions.*2026-01-05.*MSFT"):
        DailyEventBacktester().run(incomplete, lambda _: hold(), expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_can_opt_into_causal_sparse_equity_listing_history(bars) -> None:
    sparse = bars[~((bars["session"] == "2026-01-02") & (bars["symbol"] == "MSFT"))]

    result = DailyEventBacktester(
        slippage_bps=Decimal("0"),
        commission_per_share=Decimal("0"),
        commission_minimum=Decimal("0"),
    ).run(
        sparse,
        lambda _: rebalance({"MSFT": Decimal("0.50")}),
        expected_symbols=EXPECTED_SYMBOLS,
        allow_partial_symbols=("MSFT",),
    )

    assert not result.equity_curve.empty
    assert result.equity_curve.iloc[0]["target_gross_exposure"] == 0.5


def test_backtest_rejects_history_unavailable_at_the_execution_open(bars) -> None:
    future = bars.copy()
    affected = (future["session"] == "2026-01-05") & (future["symbol"] == "AAPL")
    future.loc[affected, "available_at"] = pd.Timestamp("2026-01-06 15:00:00", tz="UTC")

    with pytest.raises(FutureDataError, match="data unavailable at decision time"):
        DailyEventBacktester().run(future, lambda _: hold(), expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_rejects_symbols_outside_fixed_expected_universe(bars) -> None:
    with pytest.raises(DataValidationError, match="unexpected symbols.*MSFT"):
        DailyEventBacktester().run(bars, lambda _: hold(), expected_symbols=("AAPL",))


def test_backtest_requires_explicit_expected_universe(bars) -> None:
    with pytest.raises(DataValidationError, match="expected_symbols is required"):
        DailyEventBacktester().run(bars, lambda _: hold())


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
            lambda _: rebalance({"AAPL": weight}),
            expected_symbols=EXPECTED_SYMBOLS,
        )


def test_backtest_rejects_implicit_dictionary_decisions(bars) -> None:
    with pytest.raises(DataValidationError, match="explicit StrategyDecision"):
        DailyEventBacktester().run(bars, lambda _: {}, expected_symbols=EXPECTED_SYMBOLS)  # type: ignore[arg-type]


def test_backtest_rejects_an_unsupported_runtime_action(bars) -> None:
    invalid = StrategyDecision(
        action="liquidate",  # type: ignore[arg-type]
        targets=(),
        reason_codes=("forged_action",),
        strategy_fingerprint="test-strategy",
    )

    with pytest.raises(DataValidationError, match="unsupported action.*liquidate"):
        DailyEventBacktester().run(bars, lambda _: invalid, expected_symbols=EXPECTED_SYMBOLS)


@pytest.mark.parametrize(
    ("evidence", "message"),
    [
        ((("factor", "1"), ("factor", "2")), "keys must be unique"),
        ((("", "1"),), "non-empty keys and values"),
        ((("factor", ""),), "non-empty keys and values"),
    ],
)
def test_backtest_rejects_forged_decision_evidence(bars, evidence, message) -> None:
    invalid = StrategyDecision(
        action="hold",
        targets=(),
        reason_codes=("test_hold",),
        strategy_fingerprint="test-strategy",
        evidence=evidence,
    )

    with pytest.raises(DataValidationError, match=message):
        DailyEventBacktester().run(bars, lambda _: invalid, expected_symbols=EXPECTED_SYMBOLS)


def test_backtest_rejects_strategy_fingerprint_mismatch(bars) -> None:
    with pytest.raises(DataValidationError, match="fingerprint does not match"):
        DailyEventBacktester().run(
            bars,
            lambda _: hold(fingerprint="forged"),
            expected_symbols=EXPECTED_SYMBOLS,
            expected_strategy_fingerprint="expected",
        )
