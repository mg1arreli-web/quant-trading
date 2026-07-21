"""Typed V2.1 research universe and diversified risk strategy."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal, cast

import numpy as np

from ..errors import DataValidationError
from ..identity import sha256_json
from ..research.backtest import StrategyContext, StrategyDecision

Role = Literal["tradable", "benchmark_only"]
Instrument = Literal["equity", "etf"]

_DECIMAL_ALLOCATION_TOLERANCE = Decimal("1e-18")


@dataclass(frozen=True)
class UniverseMember:
    symbol: str
    role: Role
    instrument: Instrument
    sleeve: str | None
    sector: str
    selected_on: date
    selection_reason: str


V2_SELECTED_ON = date(2026, 7, 20)


def _member(
    symbol: str,
    *,
    role: Role = "tradable",
    instrument: Instrument = "equity",
    sleeve: str | None,
    sector: str,
    reason: str,
) -> UniverseMember:
    return UniverseMember(symbol, role, instrument, sleeve, sector, V2_SELECTED_ON, reason)


V2_UNIVERSE: tuple[UniverseMember, ...] = (
    _member("AAPL", sleeve="growth", sector="technology", reason="liquid platform leader"),
    _member("MSFT", sleeve="growth", sector="technology", reason="liquid platform leader"),
    _member("NVDA", sleeve="growth", sector="technology", reason="liquid semiconductor leader"),
    _member("GOOGL", sleeve="growth", sector="communication", reason="liquid platform leader"),
    _member("AMZN", sleeve="growth", sector="consumer_discretionary", reason="liquid commerce leader"),
    _member("META", sleeve="growth", sector="communication", reason="liquid platform leader"),
    _member("TSLA", sleeve="growth", sector="consumer_discretionary", reason="liquid manufacturing leader"),
    _member("XLF", instrument="etf", sleeve="financial", sector="financial", reason="broad financial ETF"),
    _member("KIE", instrument="etf", sleeve="financial", sector="insurance", reason="transparent insurance ETF"),
    _member("XLI", instrument="etf", sleeve="industrial", sector="industrial", reason="broad industrial ETF"),
    _member("XLB", instrument="etf", sleeve="materials", sector="materials", reason="broad materials ETF"),
    _member("XLE", instrument="etf", sleeve="energy", sector="energy", reason="broad energy ETF"),
    _member("XLV", instrument="etf", sleeve="defensive", sector="healthcare", reason="defensive sector ETF"),
    _member("XLP", instrument="etf", sleeve="defensive", sector="consumer_staples", reason="defensive sector ETF"),
    _member("XLU", instrument="etf", sleeve="defensive", sector="utilities", reason="defensive sector ETF"),
    _member("GLD", instrument="etf", sleeve="real_assets", sector="gold_proxy", reason="liquid gold ETF proxy"),
    _member(
        "PDBC",
        instrument="etf",
        sleeve="real_assets",
        sector="commodity_proxy",
        reason="diversified commodity ETF proxy",
    ),
    _member("SHY", instrument="etf", sleeve="bonds", sector="short_treasury", reason="short Treasury ETF proxy"),
    _member(
        "IEF",
        instrument="etf",
        sleeve="bonds",
        sector="intermediate_treasury",
        reason="intermediate Treasury ETF proxy",
    ),
    _member("TLT", instrument="etf", sleeve="bonds", sector="long_treasury", reason="long Treasury ETF proxy"),
    _member(
        "LQD",
        instrument="etf",
        sleeve="bonds",
        sector="investment_grade_credit",
        reason="investment-grade bond ETF proxy",
    ),
    _member("HYG", instrument="etf", sleeve="bonds", sector="high_yield_credit", reason="high-yield bond ETF proxy"),
    _member(
        "SPY",
        role="benchmark_only",
        instrument="etf",
        sleeve=None,
        sector="broad_market",
        reason="market benchmark and risk state",
    ),
    _member(
        "QQQ",
        role="benchmark_only",
        instrument="etf",
        sleeve=None,
        sector="growth_benchmark",
        reason="growth benchmark",
    ),
    _member(
        "IWM",
        role="benchmark_only",
        instrument="etf",
        sleeve=None,
        sector="small_cap_benchmark",
        reason="breadth benchmark",
    ),
)


@dataclass(frozen=True)
class DiversifiedRiskSpec:
    strategy_id: str = "diversified-risk-v2.1"
    rebalance_cadence: Literal["weekly", "monthly"] = "monthly"
    short_lookback: int = 63
    long_lookback: int = 126
    allocation_volatility_lookback: int = 63
    risk_volatility_lookback: int = 20
    annualization_sessions: int = 252
    volatility_floor: Decimal = Decimal("0.05")
    risk_volatility_ceiling: Decimal = Decimal("0.30")
    risk_off_scale: Decimal = Decimal("0.50")
    max_single_name_weight: Decimal = Decimal("0.20")
    max_gross_exposure: Decimal = Decimal("0.60")
    cash_return: Decimal = Decimal("0")
    use_trend: bool = False
    use_inverse_volatility: bool = True
    use_risk_state: bool = True
    sleeve_budgets: tuple[tuple[str, Decimal], ...] = (
        ("growth", Decimal("0.15")),
        ("financial", Decimal("0.07")),
        ("industrial", Decimal("0.08")),
        ("materials", Decimal("0.06")),
        ("energy", Decimal("0.05")),
        ("defensive", Decimal("0.05")),
        ("real_assets", Decimal("0.07")),
        ("bonds", Decimal("0.07")),
    )

    def __post_init__(self) -> None:
        if self.rebalance_cadence not in {"weekly", "monthly"}:
            raise ValueError("rebalance_cadence must be weekly or monthly")
        if self.short_lookback < 2 or self.long_lookback <= self.short_lookback:
            raise ValueError("trend lookbacks must be ordered and at least two sessions")
        if self.allocation_volatility_lookback < 2 or self.risk_volatility_lookback < 2:
            raise ValueError("volatility lookbacks must be at least two sessions")
        if self.annualization_sessions <= 0:
            raise ValueError("annualization_sessions must be positive")
        for name, value in {
            "volatility_floor": self.volatility_floor,
            "risk_volatility_ceiling": self.risk_volatility_ceiling,
            "risk_off_scale": self.risk_off_scale,
            "max_single_name_weight": self.max_single_name_weight,
            "max_gross_exposure": self.max_gross_exposure,
            "cash_return": self.cash_return,
        }.items():
            if not value.is_finite() or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.volatility_floor <= 0:
            raise ValueError("volatility_floor must be positive")
        if not Decimal("0") <= self.risk_off_scale <= Decimal("1"):
            raise ValueError("risk_off_scale must be between zero and one")
        if not Decimal("0") < self.max_single_name_weight <= Decimal("1"):
            raise ValueError("max_single_name_weight must be above zero and at most one")
        if not Decimal("0") < self.max_gross_exposure <= Decimal("1"):
            raise ValueError("max_gross_exposure must be above zero and at most one")
        if self.cash_return != 0:
            raise ValueError("cash_return must be zero because the research engine does not accrue interest")
        if self.allocation_volatility_lookback > self.long_lookback:
            raise ValueError("allocation volatility lookback cannot exceed the available trend window")
        if self.risk_volatility_lookback > self.long_lookback:
            raise ValueError("risk volatility lookback cannot exceed the available trend window")
        if len(dict(self.sleeve_budgets)) != len(self.sleeve_budgets):
            raise ValueError("sleeve budget names must be unique")
        for sleeve, budget in self.sleeve_budgets:
            if not sleeve:
                raise ValueError("sleeve budget names cannot be empty")
            if not budget.is_finite() or budget < 0:
                raise ValueError(f"sleeve budget for {sleeve} must be finite and non-negative")
        if sum(dict(self.sleeve_budgets).values(), Decimal("0")) != self.max_gross_exposure:
            raise ValueError("sleeve budgets must sum to max_gross_exposure")



def _scale_sleeve_budgets(
    budgets: tuple[tuple[str, Decimal], ...],
    *,
    max_gross_exposure: Decimal,
) -> tuple[tuple[str, Decimal], ...]:
    """Rescale sleeve budgets so they sum exactly to ``max_gross_exposure``."""
    current = sum((budget for _, budget in budgets), Decimal("0"))
    if current <= 0:
        raise ValueError("cannot scale empty sleeve budgets")
    scale = max_gross_exposure / current
    scaled = tuple((name, (budget * scale)) for name, budget in budgets)
    # Fix residual decimal drift on the last sleeve.
    total = sum((budget for _, budget in scaled), Decimal("0"))
    if total != max_gross_exposure:
        last_name, last_budget = scaled[-1]
        scaled = scaled[:-1] + ((last_name, last_budget + (max_gross_exposure - total)),)
    return scaled


def full_activation_spec() -> DiversifiedRiskSpec:
    """More offensive research profile: near-full gross, mild risk-off, weekly cadence."""
    base = DiversifiedRiskSpec()
    max_gross = Decimal("0.98")
    return DiversifiedRiskSpec(
        strategy_id="diversified-risk-full-activation",
        rebalance_cadence="weekly",
        risk_off_scale=Decimal("0.90"),
        max_single_name_weight=Decimal("0.25"),
        max_gross_exposure=max_gross,
        use_trend=False,
        use_inverse_volatility=True,
        use_risk_state=True,
        sleeve_budgets=_scale_sleeve_budgets(base.sleeve_budgets, max_gross_exposure=max_gross),
    )


@dataclass(frozen=True)
class DiversifiedRiskDecisionEvidence:
    rebalance_cadence: Literal["weekly", "monthly"]
    budget_gross: Decimal
    risk_scale: Decimal
    risk_state_gross_limit: Decimal
    spy_return_126: Decimal
    spy_volatility_20: Decimal
    target_gross: Decimal
    trend_filter_enabled: bool
    allocation_volatility: tuple[tuple[str, Decimal], ...]
    return_63: tuple[tuple[str, Decimal], ...]
    return_126: tuple[tuple[str, Decimal], ...]


def universe_symbols(universe: tuple[UniverseMember, ...] = V2_UNIVERSE) -> tuple[str, ...]:
    return tuple(sorted(member.symbol for member in universe))


def tradable_members(universe: tuple[UniverseMember, ...] = V2_UNIVERSE) -> tuple[UniverseMember, ...]:
    return tuple(member for member in universe if member.role == "tradable")


def implementation_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def universe_fingerprint(universe: tuple[UniverseMember, ...] = V2_UNIVERSE) -> str:
    return sha256_json(
        [
            {
                "symbol": member.symbol,
                "role": member.role,
                "instrument": member.instrument,
                "sleeve": member.sleeve,
                "sector": member.sector,
                "selected_on": member.selected_on,
                "selection_reason": member.selection_reason,
            }
            for member in universe
        ]
    )


def strategy_fingerprint(
    spec: DiversifiedRiskSpec,
    universe: tuple[UniverseMember, ...] = V2_UNIVERSE,
) -> str:
    return sha256_json(
        {
            "implementation_sha256": implementation_sha256(),
            "spec": {
                "strategy_id": spec.strategy_id,
                "rebalance_cadence": spec.rebalance_cadence,
                "short_lookback": spec.short_lookback,
                "long_lookback": spec.long_lookback,
                "allocation_volatility_lookback": spec.allocation_volatility_lookback,
                "risk_volatility_lookback": spec.risk_volatility_lookback,
                "annualization_sessions": spec.annualization_sessions,
                "volatility_floor": spec.volatility_floor,
                "risk_volatility_ceiling": spec.risk_volatility_ceiling,
                "risk_off_scale": spec.risk_off_scale,
                "max_single_name_weight": spec.max_single_name_weight,
                "max_gross_exposure": spec.max_gross_exposure,
                "cash_return": spec.cash_return,
                "use_trend": spec.use_trend,
                "use_inverse_volatility": spec.use_inverse_volatility,
                "use_risk_state": spec.use_risk_state,
                "sleeve_budgets": spec.sleeve_budgets,
            },
            "universe_sha256": universe_fingerprint(universe),
        }
    )


def _evidence_decimal(evidence: dict[str, str], key: str) -> Decimal:
    try:
        value = Decimal(evidence[key])
    except (InvalidOperation, KeyError, ValueError) as error:
        raise DataValidationError(f"V2 decision evidence {key} must be a decimal") from error
    if not value.is_finite():
        raise DataValidationError(f"V2 decision evidence {key} must be finite")
    return value


def validate_decision_evidence(
    decision: StrategyDecision,
    spec: DiversifiedRiskSpec,
    universe: tuple[UniverseMember, ...] = V2_UNIVERSE,
) -> DiversifiedRiskDecisionEvidence:
    """Parse and reconcile a scheduled V2 decision against its executable targets."""

    if decision.action != "rebalance":
        raise DataValidationError("V2 factor evidence is required only for rebalance decisions")
    evidence = decision.evidence_map()
    symbols = universe_symbols(universe)
    scalar_keys = {
        "rebalance_cadence",
        "budget_gross",
        "risk_scale",
        "risk_state_gross_limit",
        "spy_return_126",
        "spy_volatility_20",
        "target_gross",
        "trend_filter_enabled",
    }
    factor_keys = {
        f"{factor}:{symbol}"
        for factor in ("allocation_volatility", "return_63", "return_126")
        for symbol in symbols
    }
    required_keys = scalar_keys | factor_keys
    if set(evidence) != required_keys:
        missing = sorted(required_keys.difference(evidence))
        unexpected = sorted(set(evidence).difference(required_keys))
        raise DataValidationError(f"V2 decision evidence key mismatch: missing={missing} unexpected={unexpected}")

    cadence = evidence["rebalance_cadence"]
    if cadence not in {"weekly", "monthly"}:
        raise DataValidationError("V2 rebalance_cadence evidence must be weekly or monthly")
    parsed_cadence = cast(Literal["weekly", "monthly"], cadence)
    trend_flag = evidence["trend_filter_enabled"]
    if trend_flag not in {"True", "False"}:
        raise DataValidationError("V2 trend_filter_enabled evidence must be True or False")
    parsed = DiversifiedRiskDecisionEvidence(
        rebalance_cadence=parsed_cadence,
        budget_gross=_evidence_decimal(evidence, "budget_gross"),
        risk_scale=_evidence_decimal(evidence, "risk_scale"),
        risk_state_gross_limit=_evidence_decimal(evidence, "risk_state_gross_limit"),
        spy_return_126=_evidence_decimal(evidence, "spy_return_126"),
        spy_volatility_20=_evidence_decimal(evidence, "spy_volatility_20"),
        target_gross=_evidence_decimal(evidence, "target_gross"),
        trend_filter_enabled=trend_flag == "True",
        allocation_volatility=tuple(
            (symbol, _evidence_decimal(evidence, f"allocation_volatility:{symbol}")) for symbol in symbols
        ),
        return_63=tuple((symbol, _evidence_decimal(evidence, f"return_63:{symbol}")) for symbol in symbols),
        return_126=tuple((symbol, _evidence_decimal(evidence, f"return_126:{symbol}")) for symbol in symbols),
    )

    actual_target_gross = sum(decision.weight_map().values(), Decimal("0"))
    if abs(parsed.target_gross - actual_target_gross) > _DECIMAL_ALLOCATION_TOLERANCE:
        raise DataValidationError("V2 target_gross evidence does not match executable weights")
    if parsed.budget_gross != spec.max_gross_exposure:
        raise DataValidationError("V2 budget_gross evidence does not match the strategy specification")
    if parsed.rebalance_cadence != spec.rebalance_cadence:
        raise DataValidationError("V2 rebalance_cadence evidence does not match the strategy specification")
    risk_reasons = set(decision.reason_codes).intersection({"risk_on", "risk_off", "risk_state_disabled"})
    if len(risk_reasons) != 1:
        raise DataValidationError("V2 decision must contain exactly one risk-state reason")
    risk_reason = next(iter(risk_reasons))
    expected_risk_reason = "risk_state_disabled"
    if spec.use_risk_state:
        expected_risk_reason = (
            "risk_on"
            if parsed.spy_return_126 > 0 and parsed.spy_volatility_20 <= spec.risk_volatility_ceiling
            else "risk_off"
        )
    if risk_reason != expected_risk_reason:
        raise DataValidationError("V2 risk-state reason does not match the SPY factor evidence")
    expected_scale = spec.risk_off_scale if risk_reason == "risk_off" else Decimal("1")
    if parsed.risk_scale != expected_scale:
        raise DataValidationError("V2 risk_scale evidence does not match the risk-state reason")
    if abs(parsed.risk_state_gross_limit - spec.max_gross_exposure * expected_scale) > _DECIMAL_ALLOCATION_TOLERANCE:
        raise DataValidationError("V2 risk-state gross evidence does not match the strategy specification")
    if parsed.trend_filter_enabled != spec.use_trend:
        raise DataValidationError("V2 trend-filter evidence does not match the strategy specification")
    if parsed.spy_return_126 != dict(parsed.return_126)["SPY"]:
        raise DataValidationError("V2 SPY return evidence does not match the per-symbol factor")
    if parsed.spy_volatility_20 < 0 or any(value < 0 for _, value in parsed.allocation_volatility):
        raise DataValidationError("V2 volatility evidence must be non-negative")
    return parsed


def validate_decision_schedule(
    decision: StrategyDecision,
    spec: DiversifiedRiskSpec,
    decision_session: date,
    execution_session: date,
) -> None:
    """Reconcile cadence reason codes with the actual D-1 to D execution sessions."""

    if "warmup" in decision.reason_codes:
        if decision.action != "hold":
            raise DataValidationError("V2 warmup decisions must be HOLD")
        return
    if spec.rebalance_cadence == "monthly":
        same_period = (execution_session.year, execution_session.month) == (
            decision_session.year,
            decision_session.month,
        )
    else:
        same_period = (execution_session.isocalendar().year, execution_session.isocalendar().week) == (
            decision_session.isocalendar().year,
            decision_session.isocalendar().week,
        )
    cadence_reasons = {
        "weekly_cadence",
        "monthly_cadence",
        "weekly_rebalance",
        "monthly_rebalance",
    }
    observed_cadence_reasons = set(decision.reason_codes).intersection(cadence_reasons)
    if len(observed_cadence_reasons) != 1:
        raise DataValidationError("V2 decision must contain exactly one cadence reason")
    cadence_reason = f"{spec.rebalance_cadence}_cadence"
    rebalance_reason = f"{spec.rebalance_cadence}_rebalance"
    if same_period:
        if decision.action != "hold" or cadence_reason not in decision.reason_codes:
            raise DataValidationError(
                "V2 decision action does not match its cadence period: "
                f"cadence={spec.rebalance_cadence} action={decision.action} reason_codes={decision.reason_codes} "
                f"decision_session={decision_session} execution_session={execution_session}"
            )
    elif decision.action != "rebalance" or rebalance_reason not in decision.reason_codes:
        raise DataValidationError(
            "V2 decision action does not match its cadence boundary: "
            f"cadence={spec.rebalance_cadence} action={decision.action} reason_codes={decision.reason_codes} "
            f"decision_session={decision_session} execution_session={execution_session}"
        )


def _allocate_capped(
    scores: dict[str, Decimal],
    budget: Decimal,
    cap: Decimal,
) -> dict[str, Decimal]:
    if not budget.is_finite() or not cap.is_finite() or budget < 0 or cap <= 0:
        raise DataValidationError("allocation budget and cap are infeasible")
    if any(not score.is_finite() or score <= 0 for score in scores.values()):
        raise DataValidationError("allocation scores must be finite and positive")
    if not scores or budget == 0:
        return {}
    if budget > cap * len(scores):
        raise DataValidationError("single-name cap cannot satisfy the allocation budget")

    remaining = dict(sorted(scores.items()))
    remaining_budget = budget
    allocated: dict[str, Decimal] = {}
    while remaining and remaining_budget > 0:
        total_score = sum(remaining.values(), Decimal("0"))
        provisional = {symbol: remaining_budget * score / total_score for symbol, score in remaining.items()}
        capped = [symbol for symbol, weight in provisional.items() if weight > cap]
        if not capped:
            last_symbol = next(reversed(provisional))
            provisional[last_symbol] = remaining_budget - sum(
                (weight for symbol, weight in provisional.items() if symbol != last_symbol),
                Decimal("0"),
            )
            allocated.update(provisional)
            break
        for symbol in capped:
            allocated[symbol] = cap
            remaining_budget -= cap
            del remaining[symbol]
        if remaining_budget < 0:
            raise DataValidationError("single-name cap cannot satisfy the allocation budget")
    if sum(allocated.values(), Decimal("0")) != budget or any(weight > cap for weight in allocated.values()):
        raise DataValidationError("capped allocation did not satisfy its budget")
    return allocated


class DiversifiedRiskStrategy:
    def __init__(
        self,
        spec: DiversifiedRiskSpec | None = None,
        universe: tuple[UniverseMember, ...] = V2_UNIVERSE,
    ) -> None:
        self.spec = spec or DiversifiedRiskSpec()
        self.universe = universe
        symbols = universe_symbols(universe)
        if len(symbols) != len(set(symbols)):
            raise ValueError("V2 universe symbols must be unique")
        sleeves = dict(self.spec.sleeve_budgets)
        for member in universe:
            if member.role == "tradable" and member.sleeve not in sleeves:
                raise ValueError(f"tradable member {member.symbol} has no configured sleeve budget")
            if member.role == "benchmark_only" and member.sleeve is not None:
                raise ValueError(f"benchmark member {member.symbol} cannot have a tradable sleeve")
        for sleeve, budget in self.spec.sleeve_budgets:
            capacity = sum(member.sleeve == sleeve for member in tradable_members(universe))
            if budget > self.spec.max_single_name_weight * capacity:
                raise ValueError(f"sleeve budget for {sleeve} exceeds its single-name-cap capacity")
        if "SPY" not in symbols:
            raise ValueError("V2 universe requires SPY for its lagged risk state")
        self.fingerprint = strategy_fingerprint(self.spec, self.universe)

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        current_iso = context.execution_session.isocalendar()
        previous_iso = context.decision_session.isocalendar()
        same_cadence_period = (
            (context.execution_session.year, context.execution_session.month)
            == (context.decision_session.year, context.decision_session.month)
            if self.spec.rebalance_cadence == "monthly"
            else (current_iso.year, current_iso.week) == (previous_iso.year, previous_iso.week)
        )
        if same_cadence_period:
            return StrategyDecision.hold(
                reason_codes=("scheduled_hold", f"{self.spec.rebalance_cadence}_cadence"),
                strategy_fingerprint=self.fingerprint,
            )

        pivot = context.history.pivot(index="session", columns="symbol", values="close").sort_index()
        expected = universe_symbols(self.universe)
        missing = set(expected).difference(pivot.columns)
        if missing:
            raise DataValidationError(f"V2 history is missing universe symbols: {sorted(missing)}")
        required_observations = self.spec.long_lookback + 1
        if len(pivot) < required_observations:
            return StrategyDecision.hold(
                reason_codes=("warmup", f"requires_{required_observations}_closes"),
                strategy_fingerprint=self.fingerprint,
            )

        window = pivot.loc[:, expected].tail(required_observations)
        numeric = window.to_numpy(dtype=float)
        if window.isna().any().any() or not np.isfinite(numeric).all():
            raise DataValidationError("V2 strategy window contains missing or non-finite closes")

        latest = window.iloc[-1]
        return_short = latest / window.iloc[-(self.spec.short_lookback + 1)] - 1
        return_long = latest / window.iloc[0] - 1
        composite = (return_short + return_long) / 2
        daily_returns = window.pct_change(fill_method=None).dropna()
        annualized_volatility = daily_returns.tail(self.spec.allocation_volatility_lookback).std(ddof=1) * math.sqrt(
            self.spec.annualization_sessions
        )
        risk_volatility = daily_returns["SPY"].tail(self.spec.risk_volatility_lookback).std(ddof=1) * math.sqrt(
            self.spec.annualization_sessions
        )
        if not np.isfinite(annualized_volatility.to_numpy(dtype=float)).all() or not math.isfinite(
            float(risk_volatility)
        ):
            raise DataValidationError("V2 strategy produced non-finite realized volatility")

        risk_on = float(return_long["SPY"]) > 0 and float(risk_volatility) <= float(self.spec.risk_volatility_ceiling)
        risk_scale = Decimal("1") if risk_on or not self.spec.use_risk_state else self.spec.risk_off_scale
        risk_reason = "risk_on" if risk_on else "risk_off"
        if not self.spec.use_risk_state:
            risk_reason = "risk_state_disabled"
        reasons = [f"{self.spec.rebalance_cadence}_rebalance", risk_reason]
        budgets = dict(self.spec.sleeve_budgets)
        weights: dict[str, Decimal] = {}
        for sleeve, base_budget in self.spec.sleeve_budgets:
            members = [member for member in tradable_members(self.universe) if member.sleeve == sleeve]
            active = [member for member in members if not self.spec.use_trend or float(composite[member.symbol]) > 0]
            if not active:
                reasons.append(f"inactive_sleeve:{sleeve}")
                continue
            allocation_scores: dict[str, Decimal] = {}
            for member in active:
                if self.spec.use_inverse_volatility:
                    volatility = max(
                        Decimal(str(float(annualized_volatility[member.symbol]))),
                        self.spec.volatility_floor,
                    )
                    allocation_scores[member.symbol] = Decimal("1") / volatility
                else:
                    allocation_scores[member.symbol] = Decimal("1")
            weights.update(
                _allocate_capped(
                    allocation_scores,
                    budgets[sleeve] * risk_scale,
                    self.spec.max_single_name_weight,
                )
            )

        gross = sum((weights[symbol] for symbol in sorted(weights)), Decimal("0"))
        if gross - self.spec.max_gross_exposure > _DECIMAL_ALLOCATION_TOLERANCE:
            raise DataValidationError("V2 strategy exceeded its gross-exposure specification")
        if any(weight > self.spec.max_single_name_weight for weight in weights.values()):
            raise DataValidationError("V2 strategy exceeded its single-name weight specification")
        member_by_symbol = {member.symbol: member for member in tradable_members(self.universe)}
        for sleeve, base_budget in self.spec.sleeve_budgets:
            sleeve_gross = sum(
                (weight for symbol, weight in weights.items() if member_by_symbol[symbol].sleeve == sleeve),
                Decimal("0"),
            )
            if sleeve_gross - base_budget * risk_scale > _DECIMAL_ALLOCATION_TOLERANCE:
                raise DataValidationError(f"V2 strategy exceeded the {sleeve} sleeve budget")
        if not weights:
            reasons.append("all_trends_inactive")
        evidence: dict[str, object] = {
            "rebalance_cadence": self.spec.rebalance_cadence,
            "budget_gross": self.spec.max_gross_exposure,
            "risk_scale": risk_scale,
            "risk_state_gross_limit": self.spec.max_gross_exposure * risk_scale,
            "spy_return_126": float(return_long["SPY"]),
            "spy_volatility_20": float(risk_volatility),
            "target_gross": gross,
            "trend_filter_enabled": self.spec.use_trend,
        }
        for symbol in expected:
            evidence[f"allocation_volatility:{symbol}"] = float(annualized_volatility[symbol])
            evidence[f"return_126:{symbol}"] = float(return_long[symbol])
            evidence[f"return_63:{symbol}"] = float(return_short[symbol])
        return StrategyDecision.rebalance(
            weights,
            reason_codes=tuple(reasons),
            strategy_fingerprint=self.fingerprint,
            evidence=evidence,
        )
