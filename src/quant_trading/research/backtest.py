"""A daily, time-consistent event backtester for deterministic dry-run research."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd

from ..data.validation import validate_bars, visible_as_of
from ..errors import DataValidationError, InsufficientHistoryError

WeightFunction = Callable[[pd.DataFrame], dict[str, Decimal]]


@dataclass(frozen=True)
class BacktestResult:
    equity_curve: pd.DataFrame
    weights_by_execution_session: dict[pd.Timestamp, dict[str, Decimal]]


class DailyEventBacktester:
    """Execute D-day opens from signals calculated on information available by D open."""

    def __init__(
        self,
        initial_capital: Decimal = Decimal("100000"),
        slippage_bps: Decimal = Decimal("5"),
        commission_per_share: Decimal = Decimal("0.005"),
        commission_minimum: Decimal = Decimal("1"),
    ) -> None:
        self.initial_capital = initial_capital
        self.slippage_bps = slippage_bps
        self.commission_per_share = commission_per_share
        self.commission_minimum = commission_minimum

    def run(self, bars: pd.DataFrame, strategy: WeightFunction) -> BacktestResult:
        checked = validate_bars(bars)
        sessions = list(checked["session"].drop_duplicates().sort_values())
        if len(sessions) < 2:
            raise DataValidationError("at least two sessions are required for a D-1-to-D backtest")

        cash = self.initial_capital
        holdings: dict[str, Decimal] = {}
        rows: list[dict[str, object]] = []
        weights_by_session: dict[pd.Timestamp, dict[str, Decimal]] = {}

        for execution_session in sessions[1:]:
            day_rows = checked[checked["session"] == execution_session].set_index("symbol")
            previous_session = sessions[sessions.index(execution_session) - 1]
            decision_ts = pd.Timestamp(
                datetime.combine(
                    execution_session.date(),
                    time(9, 30),
                    tzinfo=ZoneInfo("America/New_York"),
                ).astimezone(timezone.utc)
            )
            opens = {symbol: Decimal(str(day_rows.loc[symbol, "open"])) for symbol in day_rows.index}
            closes = {symbol: Decimal(str(day_rows.loc[symbol, "close"])) for symbol in day_rows.index}
            marked_holdings = (holdings.get(symbol, Decimal("0")) * opens[symbol] for symbol in opens)
            pretrade_value = cash + sum(marked_holdings, Decimal("0"))
            history = checked[checked["session"] <= previous_session]
            visible_history = visible_as_of(history, decision_ts.to_pydatetime())
            try:
                weights = strategy(visible_history)
            except InsufficientHistoryError:
                # A valid warm-up period means no rebalance—not an implicit liquidation.
                weights_by_session[execution_session] = {}
                missing_close = set(holdings).difference(closes)
                if missing_close:
                    raise DataValidationError(f"cannot mark holdings to market: {sorted(missing_close)}")
                end_value = cash + sum(
                    (quantity * closes[symbol] for symbol, quantity in holdings.items()), Decimal("0")
                )
                current_gross = (
                    sum((quantity * opens[symbol] for symbol, quantity in holdings.items()), Decimal("0"))
                    / pretrade_value
                    if pretrade_value > 0
                    else Decimal("0")
                )
                rows.append(
                    {
                        "execution_session": execution_session,
                        "decision_session": previous_session,
                        "portfolio_value": float(end_value),
                        "cash": float(cash),
                        "gross_exposure": float(current_gross),
                        "transaction_costs": 0.0,
                    }
                )
                continue
            weights_by_session[execution_session] = weights

            if any(symbol not in day_rows.index for symbol in weights):
                raise DataValidationError("strategy returned a symbol without an executable opening bar")
            gross = sum(weights.values(), Decimal("0"))
            if gross > Decimal("1"):
                raise DataValidationError("strategy requested leveraged gross exposure")

            target_holdings = {
                symbol: (pretrade_value * weight / opens[symbol]) if weight > 0 else Decimal("0")
                for symbol, weight in weights.items()
            }
            all_symbols = set(holdings).union(target_holdings)
            total_costs = Decimal("0")
            for symbol in all_symbols:
                if symbol not in opens:
                    raise DataValidationError(f"cannot rebalance {symbol}: execution price missing")
                delta = target_holdings.get(symbol, Decimal("0")) - holdings.get(symbol, Decimal("0"))
                if delta == 0:
                    continue
                slippage_multiplier = (
                    Decimal("1") + self.slippage_bps / Decimal("10000")
                    if delta > 0
                    else Decimal("1") - self.slippage_bps / Decimal("10000")
                )
                execution_price = opens[symbol] * slippage_multiplier
                commission = max(self.commission_minimum, abs(delta) * self.commission_per_share)
                cash -= delta * execution_price + commission
                total_costs += abs(delta) * abs(execution_price - opens[symbol]) + commission
                holdings[symbol] = target_holdings.get(symbol, Decimal("0"))

            end_value = cash + sum((quantity * closes[symbol] for symbol, quantity in holdings.items()), Decimal("0"))
            rows.append(
                {
                    "execution_session": execution_session,
                    "decision_session": previous_session,
                    "portfolio_value": float(end_value),
                    "cash": float(cash),
                    "gross_exposure": float(sum(weights.values(), Decimal("0"))),
                    "transaction_costs": float(total_costs),
                }
            )

        return BacktestResult(pd.DataFrame(rows).set_index("execution_session"), weights_by_session)
