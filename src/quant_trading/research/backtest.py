"""A daily, time-consistent event backtester for deterministic dry-run research."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, cast

import pandas as pd

from ..calendar import session_open, sessions_in_range
from ..data.validation import normalize_expected_symbols, require_all_sessions_complete, validate_bars
from ..errors import DataValidationError, FutureDataError


@dataclass(frozen=True)
class StrategyContext:
    """Information available for a D-1 decision executed at the D open."""

    history: pd.DataFrame
    decision_session: pd.Timestamp
    execution_session: pd.Timestamp


@dataclass(frozen=True)
class StrategyDecision:
    """An explicit hold or rebalance instruction for the research engine."""

    action: Literal["hold", "rebalance"]
    targets: tuple[tuple[str, Decimal], ...]
    reason_codes: tuple[str, ...]
    strategy_fingerprint: str
    evidence: tuple[tuple[str, str], ...] = ()

    @classmethod
    def hold(
        cls,
        *,
        reason_codes: tuple[str, ...],
        strategy_fingerprint: str,
        evidence: Mapping[str, object] | None = None,
    ) -> "StrategyDecision":
        return cls(
            action="hold",
            targets=(),
            reason_codes=reason_codes,
            strategy_fingerprint=strategy_fingerprint,
            evidence=tuple(sorted((key, str(value)) for key, value in (evidence or {}).items())),
        )

    @classmethod
    def rebalance(
        cls,
        weights: Mapping[str, Decimal],
        *,
        reason_codes: tuple[str, ...],
        strategy_fingerprint: str,
        evidence: Mapping[str, object] | None = None,
    ) -> "StrategyDecision":
        return cls(
            action="rebalance",
            targets=tuple(sorted(weights.items())),
            reason_codes=reason_codes,
            strategy_fingerprint=strategy_fingerprint,
            evidence=tuple(sorted((key, str(value)) for key, value in (evidence or {}).items())),
        )

    def weight_map(self) -> dict[str, Decimal]:
        return dict(self.targets)

    def evidence_map(self) -> dict[str, str]:
        return dict(self.evidence)


WeightFunction = Callable[[StrategyContext], StrategyDecision]

_DECIMAL_RECONSTRUCTION_ABSOLUTE_TOLERANCE = Decimal("1e-12")
_DECIMAL_RECONSTRUCTION_RELATIVE_TOLERANCE = Decimal("1e-24")


def _decimal_reconstruction_matches(reconstructed: Decimal, actual: Decimal) -> bool:
    scale = max(abs(reconstructed), abs(actual), Decimal("1"))
    tolerance = max(
        _DECIMAL_RECONSTRUCTION_ABSOLUTE_TOLERANCE,
        scale * _DECIMAL_RECONSTRUCTION_RELATIVE_TOLERANCE,
    )
    return abs(reconstructed - actual) <= tolerance


@dataclass(frozen=True)
class BacktestResult:
    equity_curve: pd.DataFrame
    weights_by_execution_session: dict[pd.Timestamp, dict[str, Decimal]]
    decisions_by_execution_session: dict[pd.Timestamp, StrategyDecision]
    net_contributions: pd.DataFrame


class DailyEventBacktester:
    """Execute D-day opens from signals calculated on information available by D open."""

    def __init__(
        self,
        initial_capital: Decimal = Decimal("100000"),
        slippage_bps: Decimal = Decimal("5"),
        commission_per_share: Decimal = Decimal("0.005"),
        commission_minimum: Decimal = Decimal("1"),
    ) -> None:
        for name, value in {
            "initial_capital": initial_capital,
            "slippage_bps": slippage_bps,
            "commission_per_share": commission_per_share,
            "commission_minimum": commission_minimum,
        }.items():
            if not value.is_finite() or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if initial_capital == 0:
            raise ValueError("initial_capital must be positive")
        if slippage_bps >= Decimal("10000"):
            raise ValueError("slippage_bps must be below 10000")
        self.initial_capital = initial_capital
        self.slippage_bps = slippage_bps
        self.commission_per_share = commission_per_share
        self.commission_minimum = commission_minimum

    def run(
        self,
        bars: pd.DataFrame,
        strategy: WeightFunction,
        *,
        expected_symbols: Collection[str] | None = None,
        expected_strategy_fingerprint: str | None = None,
        allow_partial_symbols: Collection[str] = (),
    ) -> BacktestResult:
        if expected_symbols is None:
            raise DataValidationError("expected_symbols is required for a backtest")
        expected_universe = normalize_expected_symbols(expected_symbols)
        partial_symbols = set(normalize_expected_symbols(allow_partial_symbols)) if allow_partial_symbols else set()
        unexpected_partial = partial_symbols.difference(expected_universe)
        if unexpected_partial:
            raise DataValidationError(f"partial symbols are outside expected universe: {sorted(unexpected_partial)}")
        if partial_symbols:
            checked = validate_bars(bars, expected_symbols=expected_universe)
            required_each_session = set(expected_universe).difference(partial_symbols)
            incomplete: list[str] = []
            for session, session_bars in checked.groupby("session", sort=True):
                missing_required = sorted(required_each_session.difference(session_bars["symbol"]))
                if missing_required:
                    session_timestamp = cast(pd.Timestamp, session)
                    incomplete.append(
                        f"{session_timestamp.date().isoformat()} missing={missing_required}"
                    )
            if incomplete:
                raise DataValidationError(f"bars contain incomplete required sessions: {incomplete[:3]}")
        else:
            checked = require_all_sessions_complete(bars, expected_symbols=expected_universe)
        sessions: list[pd.Timestamp] = [
            pd.Timestamp(value) for value in checked["session"].drop_duplicates().sort_values()
        ]
        latest_available_by_session = checked.groupby("session", sort=True)["available_at"].max().cummax()
        observed_dates = tuple(session.date() for session in sessions)
        calendar_dates = sessions_in_range(observed_dates[0], observed_dates[-1])
        if observed_dates != calendar_dates:
            observed = set(observed_dates)
            calendar = set(calendar_dates)
            invalid = sorted(observed.difference(calendar))
            missing_calendar = sorted(calendar.difference(observed))
            details: list[str] = []
            if invalid:
                details.append(f"non-XNYS sessions: {[session.isoformat() for session in invalid]}")
            if missing_calendar:
                details.append(
                    f"missing XNYS sessions: {[session.isoformat() for session in missing_calendar]}"
                )
            raise DataValidationError(
                "backtest sessions must be valid and contiguous XNYS sessions; " + "; ".join(details)
            )
        if len(sessions) < 2:
            raise DataValidationError("at least two sessions are required for a D-1-to-D backtest")

        cash = self.initial_capital
        holdings: dict[str, Decimal] = {}
        rows: list[dict[str, object]] = []
        contribution_rows: list[dict[str, object]] = []
        weights_by_session: dict[pd.Timestamp, dict[str, Decimal]] = {}
        decisions_by_session: dict[pd.Timestamp, StrategyDecision] = {}
        prior_end_value = self.initial_capital

        for session_index, execution_session in enumerate(sessions[1:], start=1):
            day_rows = checked[checked["session"] == execution_session].set_index("symbol")
            previous_session = sessions[session_index - 1]
            decision_ts = pd.Timestamp(session_open(execution_session.date()))
            opens = {symbol: Decimal(str(day_rows.loc[symbol, "open"])) for symbol in day_rows.index}
            closes = {symbol: Decimal(str(day_rows.loc[symbol, "close"])) for symbol in day_rows.index}
            previous_rows = checked[checked["session"] == previous_session].set_index("symbol")
            previous_closes = {
                symbol: Decimal(str(previous_rows.loc[symbol, "close"])) for symbol in previous_rows.index
            }
            opening_holdings = dict(holdings)
            missing_open = set(holdings).difference(opens)
            if missing_open:
                raise DataValidationError(f"cannot mark holdings at execution open: {sorted(missing_open)}")
            marked_holdings = (quantity * opens[symbol] for symbol, quantity in holdings.items())
            pretrade_value = cash + sum(marked_holdings, Decimal("0"))
            history = checked[checked["session"] <= previous_session].copy()
            if latest_available_by_session.loc[previous_session] > decision_ts:
                future = history[history["available_at"] > decision_ts]
                examples = future[["symbol", "session", "available_at"]].head(3).to_dict("records")
                raise FutureDataError(f"data unavailable at decision time: {examples}")
            decision = strategy(
                StrategyContext(
                    history=history,
                    decision_session=previous_session,
                    execution_session=execution_session,
                )
            )
            if not isinstance(decision, StrategyDecision):
                raise DataValidationError("strategy must return an explicit StrategyDecision")
            if decision.action not in ("hold", "rebalance"):
                raise DataValidationError(f"strategy returned an unsupported action: {decision.action!r}")
            if not decision.strategy_fingerprint:
                raise DataValidationError("strategy decision fingerprint cannot be empty")
            if (
                expected_strategy_fingerprint is not None
                and decision.strategy_fingerprint != expected_strategy_fingerprint
            ):
                raise DataValidationError("strategy decision fingerprint does not match the runner specification")
            if not decision.reason_codes or any(not reason for reason in decision.reason_codes):
                raise DataValidationError("strategy decision must include non-empty reason codes")
            if len(decision.evidence_map()) != len(decision.evidence):
                raise DataValidationError("strategy decision evidence keys must be unique")
            if any(not key or not value for key, value in decision.evidence):
                raise DataValidationError("strategy decision evidence must contain non-empty keys and values")
            decisions_by_session[execution_session] = decision

            if decision.action == "hold":
                if decision.targets:
                    raise DataValidationError("a hold decision cannot include target weights")
                weights_by_session[execution_session] = {}
                missing_close = set(holdings).difference(closes)
                if missing_close:
                    raise DataValidationError(f"cannot mark holdings to market: {sorted(missing_close)}")
                end_value = cash + sum(
                    (quantity * closes[symbol] for symbol, quantity in holdings.items()), Decimal("0")
                )
                contributions = {}
                for symbol in expected_universe:
                    quantity = opening_holdings.get(symbol, Decimal("0"))
                    if quantity and (symbol not in closes or symbol not in previous_closes):
                        raise DataValidationError(f"cannot attribute held symbol with missing bar: {symbol}")
                    contributions[symbol] = (
                        quantity * (closes[symbol] - previous_closes[symbol]) if quantity else Decimal("0")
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
                        "execution_timestamp": decision_ts,
                        "decision_session": previous_session,
                        "portfolio_value": float(end_value),
                        "cash": float(cash),
                        "gross_exposure": float(current_gross),
                        "target_gross_exposure": None,
                        "turnover": 0.0,
                        "transaction_costs": 0.0,
                        "strategy_action": decision.action,
                        "reason_codes": "|".join(decision.reason_codes),
                        "strategy_fingerprint": decision.strategy_fingerprint,
                    }
                )
                contribution_rows.append({"execution_session": execution_session, **contributions})
                if not _decimal_reconstruction_matches(
                    sum(contributions.values(), Decimal("0")),
                    end_value - prior_end_value,
                ):
                    raise DataValidationError(
                        "per-symbol contribution reconstruction does not match portfolio value on "
                        f"{execution_session.date().isoformat()}"
                    )
                prior_end_value = end_value
                continue

            weights = decision.weight_map()
            if len(weights) != len(decision.targets):
                raise DataValidationError("strategy returned duplicate target symbols")
            if any(symbol not in day_rows.index for symbol in weights):
                raise DataValidationError("strategy returned a symbol without an executable opening bar")
            for symbol, weight in weights.items():
                if not isinstance(weight, Decimal):
                    raise DataValidationError(f"strategy weight for {symbol} must be a Decimal")
                if not weight.is_finite():
                    raise DataValidationError(f"strategy returned a non-finite weight for {symbol}")
                if weight < 0:
                    raise DataValidationError(f"strategy returned a negative weight for {symbol}")
            weights_by_session[execution_session] = weights
            gross = sum(weights.values(), Decimal("0"))
            if gross > Decimal("1"):
                raise DataValidationError("strategy requested leveraged gross exposure")

            target_holdings = {
                symbol: (pretrade_value * weight / opens[symbol]) if weight > 0 else Decimal("0")
                for symbol, weight in weights.items()
            }
            all_symbols = set(holdings).union(target_holdings)
            total_costs = Decimal("0")
            traded_notional = Decimal("0")
            costs_by_symbol = {symbol: Decimal("0") for symbol in expected_universe}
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
                traded_notional += abs(delta) * opens[symbol]
                total_costs += abs(delta) * abs(execution_price - opens[symbol]) + commission
                costs_by_symbol[symbol] += abs(delta) * abs(execution_price - opens[symbol]) + commission
                holdings[symbol] = target_holdings.get(symbol, Decimal("0"))

            holdings = {symbol: quantity for symbol, quantity in holdings.items() if quantity != 0}

            if cash < 0:
                raise DataValidationError(
                    "target weights plus transaction costs require implicit borrowing; reduce gross exposure"
                )

            end_value = cash + sum((quantity * closes[symbol] for symbol, quantity in holdings.items()), Decimal("0"))
            post_trade_value = cash + sum(
                (quantity * opens[symbol] for symbol, quantity in holdings.items()), Decimal("0")
            )
            realized_gross = (
                sum((quantity * opens[symbol] for symbol, quantity in holdings.items()), Decimal("0"))
                / post_trade_value
                if post_trade_value > 0
                else Decimal("0")
            )
            contributions = {}
            for symbol in expected_universe:
                opening_quantity = opening_holdings.get(symbol, Decimal("0"))
                closing_quantity = holdings.get(symbol, Decimal("0"))
                if (opening_quantity or closing_quantity) and (
                    symbol not in opens or symbol not in closes or (opening_quantity and symbol not in previous_closes)
                ):
                    raise DataValidationError(f"cannot attribute traded symbol with missing bar: {symbol}")
                overnight = (
                    opening_quantity * (opens[symbol] - previous_closes[symbol])
                    if opening_quantity
                    else Decimal("0")
                )
                intraday = closing_quantity * (closes[symbol] - opens[symbol]) if closing_quantity else Decimal("0")
                contributions[symbol] = overnight + intraday - costs_by_symbol[symbol]
            rows.append(
                {
                    "execution_session": execution_session,
                    "execution_timestamp": decision_ts,
                    "decision_session": previous_session,
                    "portfolio_value": float(end_value),
                    "cash": float(cash),
                    "gross_exposure": float(realized_gross),
                    "target_gross_exposure": float(sum(weights.values(), Decimal("0"))),
                    "turnover": float(traded_notional / pretrade_value) if pretrade_value > 0 else 0.0,
                    "transaction_costs": float(total_costs),
                    "strategy_action": decision.action,
                    "reason_codes": "|".join(decision.reason_codes),
                    "strategy_fingerprint": decision.strategy_fingerprint,
                }
            )
            contribution_rows.append({"execution_session": execution_session, **contributions})
            if not _decimal_reconstruction_matches(
                sum(contributions.values(), Decimal("0")),
                end_value - prior_end_value,
            ):
                raise DataValidationError(
                    "per-symbol contribution reconstruction does not match portfolio value on "
                    f"{execution_session.date().isoformat()}"
                )
            prior_end_value = end_value

        return BacktestResult(
            pd.DataFrame(rows).set_index("execution_session"),
            weights_by_session,
            decisions_by_session,
            pd.DataFrame(contribution_rows).set_index("execution_session"),
        )
