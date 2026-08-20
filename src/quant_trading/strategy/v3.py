"""V3.1 research strategy: dynamic Nasdaq-tech selection with explicit hedge sleeves.

Design goals (vs V2.1):
- aggressive tech core in risk-on regimes (up to 85% gross) instead of a 60% diversified cap;
- explicit hedge sleeve: VIX-futures ETFs, a synthetic QQQ protective put, gold, duration,
  dollar and defensive sectors;
- weekly scheduled selection with daily emergency de-risk;
- VIX-driven regime overlay (level + term-structure proxy + QQQ trend);
- optional deep-learning cross-sectional overlay blended with momentum.

The default candidate contains engine-traded instruments only. The legacy synthetic-put
implementation remains available for an explicitly labelled scenario, but is excluded from
the default replay and every promotion gate.

All portfolio construction is precomputed causally. For execution session E, features have
market session no later than the previous XNYS session D and their availability is checked
against E's UTC open. The strategy object replays the target schedule, keeping the backtest
strategy call a pure lookup.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from decimal import ROUND_DOWN, Decimal
from pathlib import Path
from typing import Any, Iterable, Literal

import numpy as np
import pandas as pd

from ..calendar import session_open, sessions_in_range
from ..errors import DataValidationError
from ..research.backtest import StrategyContext, StrategyDecision

Role = Literal["tradable", "benchmark_only"]
Instrument = Literal["equity", "etf", "index", "synthetic_option"]

TECH_CORE: tuple[str, ...] = (
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "AMD", "QCOM",
    "INTC", "MU", "MRVL", "TSM", "ASML", "KLAC", "LRCX", "AMAT", "TXN", "CRM",
    "ORCL", "ADBE", "NFLX", "PANW", "CRWD", "SMCI",
)
VOL_HEDGE: tuple[str, ...] = ("VIXY", "UVXY", "VXX")
DEFENSIVE: tuple[str, ...] = ("GLD", "TLT", "IEF", "UUP", "XLP", "XLU", "XLV")
BENCHMARKS: tuple[str, ...] = ("QQQ", "SPY", "IWM", "VIX")
SYNTHETIC_PUT = "QQQPUT"

V3_SELECTED_ON = date(2026, 8, 2)

_NON_CORE_SYMBOLS = frozenset((*VOL_HEDGE, *DEFENSIVE, *BENCHMARKS, SYNTHETIC_PUT))


@dataclass(frozen=True)
class V3Member:
    symbol: str
    role: Role
    instrument: Instrument
    sleeve: str | None
    reason: str


def _v3_universe() -> tuple[V3Member, ...]:
    members: list[V3Member] = []
    for symbol in TECH_CORE:
        members.append(V3Member(symbol, "tradable", "equity", "tech_core", "liquid Nasdaq tech mainline"))
    for symbol in VOL_HEDGE:
        members.append(V3Member(symbol, "tradable", "etf", "volatility_hedge", "VIX futures ETF tail hedge"))
    members.append(V3Member(SYNTHETIC_PUT, "tradable", "synthetic_option", "put_overlay",
                            "synthetic 5% OTM monthly QQQ put, Black-Scholes marked"))
    for symbol in DEFENSIVE:
        members.append(V3Member(symbol, "tradable", "etf", "defensive_hedge", "defensive / safe-haven sleeve"))
    members.append(V3Member("QQQ", "benchmark_only", "etf", None, "growth benchmark"))
    members.append(V3Member("SPY", "benchmark_only", "etf", None, "broad benchmark"))
    members.append(V3Member("IWM", "benchmark_only", "etf", None, "breadth benchmark"))
    members.append(V3Member("VIX", "benchmark_only", "index", None, "regime input, not tradable"))
    return tuple(members)


V3_UNIVERSE = _v3_universe()


def v3_symbols(
    *,
    include_put: bool = True,
    core_candidates: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Return the engine coverage symbols for a supplied catalog candidate set."""

    core = tuple(core_candidates) if core_candidates is not None else TECH_CORE
    symbols = set((*core, *VOL_HEDGE, *DEFENSIVE, *BENCHMARKS))
    if include_put:
        symbols.add(SYNTHETIC_PUT)
    return tuple(sorted(symbols))


@dataclass(frozen=True)
class PutSpec:
    """Synthetic protective put rolled into a self-financing strategy index.

    Each month (first XNYS session) a fresh 5% OTM, 21-session put is "bought" on QQQ.
    The published series is a continuous net-asset index of that rolling strategy:
    daily marks follow the held vintage's Black-Scholes value; on roll days the index
    carries a ``roll_cost`` haircut (bid/ask + friction). The index is reverse-split
    """

    moneyness: float = 0.95
    tenor_sessions: int = 21
    risk_free: float = 0.04
    iv_floor: float = 0.12
    iv_cap: float = 1.50
    iv_vol_multiplier: float = 1.10
    roll_cost: float = 0.01
    start_level: float = 10000.0


def _bs_put(spot: float, strike: float, years: float, vol: float, rate: float) -> float:
    if years <= 0 or spot <= 0 or strike <= 0:
        return max(strike - spot, 0.0)
    vol = min(max(vol, 0.01), 3.0)
    sqrt_t = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * years) / (vol * sqrt_t)
    d2 = d1 - vol * sqrt_t
    from math import erf

    def norm_cdf(x: float) -> float:
        return 0.5 * (1.0 + erf(x / math.sqrt(2.0)))
    return strike * math.exp(-rate * years) * norm_cdf(-d2) - spot * norm_cdf(-d1)


def build_synthetic_put(
    close: pd.DataFrame,
    open_: pd.DataFrame,
    put_spec: PutSpec = PutSpec(),
) -> pd.DataFrame:
    """Deterministic rolling-put strategy index (see PutSpec).

    Returns a DataFrame indexed like ``close`` with columns ``open`` and ``close``:
    a continuous, reverse-split-adjusted net asset index. IV proxy =
    max(VIX/100, 1.1 * 21d realized vol of QQQ); strike set from the prior close.
    """
    qqq_close = close["QQQ"].astype(float)
    qqq_open = open_["QQQ"].astype(float)
    vix = close["VIX"].astype(float) / 100.0
    realized = qqq_close.pct_change(fill_method=None).rolling(21).std(ddof=1) * math.sqrt(252)
    iv_proxy = pd.concat([vix, realized * put_spec.iv_vol_multiplier], axis=1).max(axis=1)
    iv_proxy = iv_proxy.clip(lower=put_spec.iv_floor, upper=put_spec.iv_cap)
    iv_proxy = iv_proxy.ffill().bfill()

    sessions = close.index
    qqq_c = qqq_close.to_numpy()
    qqq_o = qqq_open.to_numpy()
    iv_c = iv_proxy.to_numpy()
    n = len(sessions)

    prem_open = np.full(n, np.nan)
    prem_close = np.full(n, np.nan)
    is_roll = np.zeros(n, dtype=bool)
    roll_months_seen: set[tuple[int, int]] = set()
    strike = np.nan
    expiry_idx = -1

    for i, session in enumerate(sessions):
        key = (session.year, session.month)
        if key not in roll_months_seen:
            roll_months_seen.add(key)
            is_roll[i] = True
            base = qqq_c[i - 1] if i > 0 and np.isfinite(qqq_c[i - 1]) else qqq_c[i]
            strike = base * put_spec.moneyness
            expiry_idx = i + put_spec.tenor_sessions
        years = max((expiry_idx - i) / 252.0, 0.0)
        iv = iv_c[i]
        if i == expiry_idx:
            prem_close[i] = max(strike - qqq_c[i], 0.0)
            prem_open[i] = max(strike - qqq_o[i], 0.0)
        else:
            prem_open[i] = _bs_put(qqq_o[i], strike, years, iv, put_spec.risk_free)
            prem_close[i] = _bs_put(qqq_c[i], strike, years, iv, put_spec.risk_free)

    # Realistic minimum market quotes: deep-OTM QQQ puts still bid around a few cents to
    # a few dimes depending on spot. Floor at max($0.05, 5bps of the underlying price) so
    # pre-crash marks are not artificially cheap (which would fake 100x convexity).
    prem_open = np.maximum(prem_open, np.maximum(0.05, 0.0005 * qqq_o))
    prem_close = np.maximum(prem_close, np.maximum(0.05, 0.0005 * qqq_c))

    index_open = np.full(n, np.nan)
    index_close = np.full(n, np.nan)
    level = put_spec.start_level
    for i in range(n):
        if i == 0:
            index_open[i] = level
            index_close[i] = level * prem_close[i] / prem_open[i]
            continue
        if is_roll[i]:
            level = index_close[i - 1] * (1.0 - put_spec.roll_cost)
            index_open[i] = level
        else:
            index_open[i] = index_close[i - 1] * prem_open[i] / prem_close[i - 1]
        index_close[i] = max(index_open[i] * prem_close[i] / prem_open[i], 0.01)
        index_open[i] = max(index_open[i], 0.01)

    return pd.DataFrame({"open": index_open, "close": index_close}, index=sessions)


REGIMES = ("risk_on", "neutral", "risk_off", "crisis")


@dataclass(frozen=True)
class DynamicUniverseSpec:
    """Causal equity eligibility rules applied before cross-sectional ranking."""

    min_history_sessions: int = 252
    liquidity_lookback: int = 63
    min_median_dollar_volume: float = 10_000_000.0
    min_price: float = 5.0
    min_selected_names: int = 6


@dataclass(frozen=True)
class V3Spec:
    strategy_id: str = "nasdaq-tech-dynamic-v3.1"
    eval_start: date = date(2020, 2, 3)
    rebalance_weekdays: tuple[int, ...] = (4,)  # Friday execution session
    monthly_cadence: bool = False  # restrict rebalances to the first session of each month
    annualization: int = 252

    qqq_trend_ma: int = 100
    name_trend_ma: int = 50
    defensive_trend_ma: int = 100
    vix_calm: float = 20.0
    vix_stress: float = 30.0
    vix_crisis: float = 35.0
    vix_ratio_stress: float = 1.15
    spy_vol_ceiling: float = 0.40

    # regime -> (core, vol_hedge, put_overlay, defensive) gross budgets
    regime_budgets: dict[str, tuple[float, float, float, float]] = field(
        default_factory=lambda: {
            "risk_on": (0.96, 0.00, 0.00, 0.02),
            "neutral": (0.82, 0.02, 0.00, 0.08),
            "risk_off": (0.55, 0.03, 0.00, 0.12),
            "crisis": (0.30, 0.07, 0.00, 0.15),
        }
    )
    uvxy_share: dict[str, float] = field(
        default_factory=lambda: {"risk_on": 0.0, "neutral": 0.0, "risk_off": 0.0, "crisis": 0.35}
    )

    universe: DynamicUniverseSpec = field(default_factory=DynamicUniverseSpec)

    top_n: int = 12
    buffer_keep: int = 16
    max_single_name: float = 0.12
    vol_lookback: int = 63
    vol_floor: float = 0.10
    momentum_windows: tuple[int, ...] = (21, 63, 126)
    momentum_weights: tuple[float, ...] = (0.30, 0.35, 0.35)
    dl_blend: float = 0.50
    turnover_cap: float = 0.35

    emergency_vix_ratio: float = 1.35
    emergency_vix_level: float = 28.0


def legacy_v3_spec() -> V3Spec:
    """Return the frozen V3.0 policy for reproducible baseline comparisons."""

    return replace(
        V3Spec(),
        strategy_id="nasdaq-tech-hedge-v3",
        rebalance_weekdays=(1, 4),
        regime_budgets={
            "risk_on": (0.90, 0.03, 0.005, 0.05),
            "neutral": (0.68, 0.05, 0.007, 0.08),
            "risk_off": (0.32, 0.09, 0.010, 0.12),
            "crisis": (0.12, 0.14, 0.015, 0.10),
        },
        uvxy_share={"risk_on": 0.0, "neutral": 0.15, "risk_off": 0.40, "crisis": 0.60},
        turnover_cap=0.50,
    )


def _rank_pct(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.rank(axis=1, pct=True)


def compute_regime_series(close: pd.DataFrame, spec: V3Spec) -> pd.Series:
    qqq = close["QQQ"].astype(float)
    vix = close["VIX"].astype(float)
    spy = close["SPY"].astype(float)
    qqq_above = qqq > qqq.rolling(spec.qqq_trend_ma).mean()
    vix5 = vix.rolling(5).mean()
    vix21 = vix.rolling(21).mean()
    ratio = vix5 / vix21
    spy_vol = spy.pct_change(fill_method=None).rolling(21).std(ddof=1) * math.sqrt(spec.annualization)

    regime = pd.Series("risk_on", index=close.index, dtype=object)
    neutral = qqq_above & ((vix > spec.vix_calm) | (ratio > spec.vix_ratio_stress))
    risk_off = (~qqq_above) | (vix > spec.vix_stress) | ((ratio > spec.vix_ratio_stress) & (vix > 24))
    crisis = ((~qqq_above) & (vix > spec.vix_crisis)) | (spy_vol > spec.spy_vol_ceiling)
    regime[neutral] = "neutral"
    regime[risk_off] = "risk_off"
    regime[crisis] = "crisis"
    warmup = qqq.rolling(spec.qqq_trend_ma).mean().isna() | ratio.isna() | spy_vol.isna()
    regime[warmup] = "neutral"
    return regime


def infer_core_candidates(
    columns: Iterable[str],
    declared: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Resolve equity candidates without binding the selector to a code-level ticker list.

    A catalog should pass its declared equity sleeve. If it does not, the conservative
    fallback excludes every known benchmark and hedge instrument from the covered columns.
    """

    covered = {str(symbol) for symbol in columns}
    candidates = covered - _NON_CORE_SYMBOLS if declared is None else covered.intersection(declared)
    return tuple(sorted(candidates))


def compute_momentum_composite(
    close: pd.DataFrame,
    spec: V3Spec,
    *,
    core_candidates: Iterable[str] | None = None,
    eligibility: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute ranks after applying the eligibility mask for each decision row."""

    tech = list(infer_core_candidates(close.columns, core_candidates))
    sub = close[tech].astype(float)
    composite = pd.DataFrame(0.0, index=close.index, columns=tech)
    for window, weight in zip(spec.momentum_windows, spec.momentum_weights, strict=True):
        ret = sub / sub.shift(window) - 1.0
        if eligibility is not None:
            ret = ret.where(eligibility.reindex(index=ret.index, columns=ret.columns, fill_value=False))
        composite += weight * _rank_pct(ret)
    return composite


def _base_eligibility(
    close: pd.DataFrame,
    volume: pd.DataFrame | None,
    candidates: tuple[str, ...],
    spec: DynamicUniverseSpec,
) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    prices = close.loc[:, list(candidates)].astype(float)
    if volume is None:
        volumes = pd.DataFrame(np.nan, index=prices.index, columns=prices.columns)
    else:
        volumes = volume.reindex(index=prices.index, columns=prices.columns).astype(float)
    history_ok = prices.notna().rolling(spec.min_history_sessions, min_periods=spec.min_history_sessions).sum()
    history_ok = history_ok.eq(spec.min_history_sessions)
    price_ok = prices.ge(spec.min_price) & np.isfinite(prices)
    dollar_volume = prices * volumes
    median_dollar_volume = dollar_volume.rolling(
        spec.liquidity_lookback,
        min_periods=spec.liquidity_lookback,
    ).median()
    liquidity_ok = median_dollar_volume.ge(spec.min_median_dollar_volume) & np.isfinite(median_dollar_volume)
    checks = {
        "history": history_ok,
        "price": price_ok,
        "liquidity": liquidity_ok,
        "median_dollar_volume": median_dollar_volume,
    }
    return history_ok & price_ok & liquidity_ok, checks


def _normalize_membership_events(events: pd.DataFrame | None) -> pd.DataFrame | None:
    if events is None:
        return None
    required = {"event_id", "symbol", "effective_from", "effective_to", "known_at"}
    missing = required.difference(events.columns)
    if missing:
        raise DataValidationError(f"membership events missing columns: {sorted(missing)}")
    normalized = events.copy()
    normalized["event_id"] = normalized["event_id"].astype(str)
    normalized["symbol"] = normalized["symbol"].astype(str)
    normalized["effective_from"] = pd.to_datetime(normalized["effective_from"], utc=True)
    normalized["effective_to"] = pd.to_datetime(normalized["effective_to"], utc=True, errors="coerce")
    normalized["known_at"] = pd.to_datetime(normalized["known_at"], utc=True)
    if "is_member" not in normalized:
        normalized["is_member"] = True
    normalized["is_member"] = normalized["is_member"].astype(bool)
    if normalized[["event_id", "symbol", "effective_from", "known_at"]].isna().any().any():
        raise DataValidationError("membership events contain null required values")
    if normalized["event_id"].eq("").any():
        raise DataValidationError("membership event_id cannot be empty")
    if normalized.duplicated(["event_id", "known_at"]).any():
        raise DataValidationError("membership event versions must be unique by event_id and known_at")
    if normalized.groupby("event_id")["symbol"].nunique().gt(1).any():
        raise DataValidationError("membership event_id cannot change symbol across revisions")
    if (normalized["effective_to"].notna() & (normalized["effective_to"] <= normalized["effective_from"])).any():
        raise DataValidationError("membership effective_to must be later than effective_from")
    return normalized.sort_values(["event_id", "known_at"]).reset_index(drop=True)


def _membership_state_at(
    events: pd.DataFrame | None,
    candidates: Iterable[str],
    *,
    decision_session: pd.Timestamp,
    decision_cutoff: pd.Timestamp,
) -> tuple[dict[str, bool], dict[str, bool]]:
    """Resolve latest-known event versions before applying their effective intervals.

    A covered ``False`` interval is distinct from missing evidence. That distinction is what
    lets the promotion gate reject a sparse membership file instead of treating it as a
    complete point-in-time universe.
    """

    symbols = tuple(candidates)
    if events is None:
        return ({symbol: True for symbol in symbols}, {symbol: False for symbol in symbols})
    known = events[(events["known_at"] < decision_cutoff) & events["symbol"].isin(symbols)]
    latest_versions = known.sort_values("known_at").groupby("event_id", sort=False).tail(1)
    active = latest_versions[
        (latest_versions["effective_from"] <= decision_session)
        & (latest_versions["effective_to"].isna() | (latest_versions["effective_to"] > decision_session))
    ]
    result = {symbol: False for symbol in symbols}
    covered = {symbol: False for symbol in symbols}
    if active.empty:
        return result, covered
    latest_by_symbol = active.sort_values("known_at").groupby("symbol", sort=False).tail(1)
    for row in latest_by_symbol.itertuples(index=False):
        symbol = str(row.symbol)
        covered[symbol] = True
        result[symbol] = bool(row.is_member)
    return result, covered


def membership_at(
    events: pd.DataFrame | None,
    candidates: Iterable[str],
    *,
    decision_session: pd.Timestamp,
    decision_cutoff: pd.Timestamp,
) -> dict[str, bool]:
    """Resolve bitemporal membership known strictly before an execution cutoff."""

    result, _covered = _membership_state_at(
        events,
        candidates,
        decision_session=decision_session,
        decision_cutoff=decision_cutoff,
    )
    return result


def membership_coverage_at(
    events: pd.DataFrame | None,
    candidates: Iterable[str],
    *,
    decision_session: pd.Timestamp,
    decision_cutoff: pd.Timestamp,
) -> dict[str, bool]:
    """Return whether every candidate has explicit latest-known state at a decision."""

    _state, covered = _membership_state_at(
        events,
        candidates,
        decision_session=decision_session,
        decision_cutoff=decision_cutoff,
    )
    return covered


def _normalize_available_at(available_at: pd.DataFrame | None, close: pd.DataFrame) -> pd.DataFrame | None:
    if available_at is None:
        return None
    normalized = available_at.reindex(index=close.index, columns=close.columns)
    for column in normalized:
        normalized[column] = pd.to_datetime(
            normalized[column], utc=True, errors="coerce"
        ).astype("datetime64[ns, UTC]")
    return normalized


def _validate_available_history(
    available_at: pd.DataFrame | None,
    close: pd.DataFrame,
    *,
    through_row: int,
    decision_cutoff: pd.Timestamp,
) -> None:
    if available_at is None:
        return
    observed = close.iloc[: through_row + 1].notna()
    availability = available_at.iloc[: through_row + 1]
    availability_ns = availability.astype("int64")
    late = availability_ns.ge(decision_cutoff.value)
    invalid = observed & (availability.isna() | late)
    if invalid.any().any():
        row_index, column_index = np.argwhere(invalid.to_numpy())[0]
        session = invalid.index[row_index]
        symbol = invalid.columns[column_index]
        raise DataValidationError(
            f"bar {symbol} {pd.Timestamp(session).date()} was not available before "
            f"decision cutoff {decision_cutoff.isoformat()}"
        )


def _normalize_dl_signals(dl_signals: pd.DataFrame | None) -> pd.DataFrame | None:
    if dl_signals is None or dl_signals.empty:
        return None
    required = {"session", "symbol", "score", "generated_at", "train_cutoff"}
    missing = required.difference(dl_signals.columns)
    if missing:
        raise DataValidationError(f"DL signals missing causal columns: {sorted(missing)}")
    signals = dl_signals.copy()
    for column in ("session", "generated_at", "train_cutoff"):
        signals[column] = pd.to_datetime(signals[column], utc=True)
    signals["symbol"] = signals["symbol"].astype(str)
    signals["score"] = signals["score"].astype(float)
    return signals


def _cap_weights(
    scores: dict[str, float],
    budget: float,
    cap: float,
    vols: dict[str, float],
    vol_floor: float,
) -> dict[str, float]:
    """Inverse-volatility water filling with a hard per-name ceiling.

    If the available names cannot absorb the sleeve budget under ``cap``, the remainder is
    cash. It is deliberately never rescaled back above the ceiling.
    """

    if not scores or budget <= 0 or cap <= 0:
        return {}
    remaining = set(scores)
    remaining_budget = min(budget, len(remaining) * cap)
    allocated: dict[str, float] = {}
    while remaining and remaining_budget > 1e-12:
        raw = {
            symbol: 1.0 / max(float(vols.get(symbol, vol_floor)), vol_floor)
            for symbol in remaining
        }
        total = sum(raw.values())
        provisional = {symbol: remaining_budget * raw[symbol] / total for symbol in remaining}
        capped = [symbol for symbol, weight in provisional.items() if weight > cap + 1e-12]
        if not capped:
            allocated.update(provisional)
            break
        for symbol in capped:
            allocated[symbol] = cap
            remaining_budget -= cap
            remaining.remove(symbol)
    return allocated


def _scale_sleeve_to_limit(
    targets: dict[str, float],
    symbols: Iterable[str],
    limit: float,
) -> float:
    """Reduce a sleeve proportionally to a hard ceiling and return forced sale weight."""

    members = [symbol for symbol in symbols if targets.get(symbol, 0.0) > 0]
    gross = sum(targets[symbol] for symbol in members)
    if gross <= limit + 1e-12:
        return 0.0
    scale = max(limit, 0.0) / gross if gross > 0 else 0.0
    removed = 0.0
    for symbol in members:
        before = targets[symbol]
        after = before * scale
        removed += before - after
        if after > 1e-6:
            targets[symbol] = after
        else:
            targets.pop(symbol, None)
    return removed


def _sleeve_grosses(targets: dict[str, float], tech: Iterable[str]) -> dict[str, float]:
    return {
        "core": sum(targets.get(symbol, 0.0) for symbol in tech),
        "volatility": sum(targets.get(symbol, 0.0) for symbol in VOL_HEDGE),
        "put": targets.get(SYNTHETIC_PUT, 0.0),
        "defensive": sum(targets.get(symbol, 0.0) for symbol in DEFENSIVE),
    }


def build_target_schedule(
    close: pd.DataFrame,
    open_: pd.DataFrame,
    spec: V3Spec,
    *,
    volume: pd.DataFrame | None = None,
    available_at: pd.DataFrame | None = None,
    core_candidates: Iterable[str] | None = None,
    membership_events: pd.DataFrame | None = None,
    dl_signals: pd.DataFrame | None = None,
    availability_evidence: Literal["observed", "assumed_eod"] = "observed",
) -> tuple[dict[date, dict[str, float]], pd.DataFrame]:
    """Causally precompute rebalance targets keyed by decision session date.

    ``membership_events`` uses stable event_id plus effective_from/effective_to and known_at. Optional model
    signals require session/symbol/score plus generated_at and train_cutoff.
    Returns (schedule, diagnostics) where diagnostics carries per-session regime/state.
    """
    del open_  # open prices are consumed by the replay engine, not by target construction
    sessions = close.index
    if not isinstance(sessions, pd.DatetimeIndex) or sessions.tz is None:
        raise DataValidationError("V3 schedule requires a timezone-aware DatetimeIndex")
    regime = compute_regime_series(close, spec)
    tech = list(infer_core_candidates(close.columns, core_candidates))
    if not tech:
        raise DataValidationError("V3 dynamic universe has no covered equity candidates")
    base_eligible, eligibility_checks = _base_eligibility(close, volume, tuple(tech), spec.universe)
    membership = _normalize_membership_events(membership_events)
    normalized_available_at = _normalize_available_at(available_at, close)
    signals = _normalize_dl_signals(dl_signals)

    momentum_returns = {
        window: close[tech].astype(float) / close[tech].astype(float).shift(window) - 1.0
        for window in spec.momentum_windows
    }

    sma_name = close[tech].rolling(spec.name_trend_ma).mean()
    defensive = [s for s in DEFENSIVE if s in close.columns]
    sma_def = {s: close[s].rolling(spec.defensive_trend_ma).mean() for s in defensive}
    vols = close.pct_change(fill_method=None).rolling(spec.vol_lookback).std(ddof=1) * math.sqrt(spec.annualization)
    vix = close["VIX"].astype(float)
    vix_ratio = vix.rolling(5).mean() / vix.rolling(21).mean()

    schedule: dict[date, dict[str, float]] = {}
    diag_rows: list[dict[str, object]] = []
    held_core: set[str] = set()
    prev_weights: dict[str, float] = {}
    applied_regime = "neutral"

    session_list = list(sessions)
    for i in range(1, len(session_list)):
        decision_ts = session_list[i - 1]
        execution_ts = session_list[i]
        decision_date = decision_ts.date()
        if decision_date < spec.eval_start:
            continue
        decision_cutoff = pd.Timestamp(session_open(execution_ts.date()))
        _validate_available_history(
            normalized_available_at,
            close,
            through_row=i - 1,
            decision_cutoff=decision_cutoff,
        )
        if spec.monthly_cadence:
            month_sessions = [s for s in session_list if (s.year, s.month) == (execution_ts.year, execution_ts.month)]
            is_rebalance_day = execution_ts == month_sessions[0]
        else:
            is_rebalance_day = execution_ts.weekday() in spec.rebalance_weekdays
        state = str(regime.iloc[i - 1])
        emergency = bool(
            vix_ratio.iloc[i - 1] > spec.emergency_vix_ratio
            and vix.iloc[i - 1] > spec.emergency_vix_level
            and state in ("risk_off", "crisis")
            and applied_regime in ("risk_on", "neutral")
        )
        if not is_rebalance_day and not emergency:
            continue
        effective_state = state
        if emergency and effective_state == "risk_off":
            effective_state = "crisis"

        core_budget, vol_budget, put_budget, def_budget = spec.regime_budgets[effective_state]

        membership_today, membership_covered = _membership_state_at(
            membership,
            tech,
            decision_session=decision_ts,
            decision_cutoff=decision_cutoff,
        )
        eligible_today = base_eligible.iloc[i - 1].copy()
        for symbol in tech:
            eligible_today.loc[symbol] = bool(eligible_today.loc[symbol]) and membership_today[symbol]

        scores = {symbol: 0.0 for symbol in tech if bool(eligible_today.loc[symbol])}
        for window, weight in zip(spec.momentum_windows, spec.momentum_weights, strict=True):
            row = momentum_returns[window].iloc[i - 1].where(eligible_today)
            ranks = row.rank(pct=True)
            for symbol in scores:
                value = float(ranks.loc[symbol])
                if math.isfinite(value):
                    scores[symbol] += weight * value
                else:
                    scores[symbol] = float("nan")

        dl_today: dict[str, float] = {}
        if signals is not None:
            today = signals[signals["session"] == decision_ts]
            if not today.empty:
                if (today["generated_at"] >= decision_cutoff).any():
                    raise DataValidationError("DL signal generated_at is not before decision cutoff")
                if (today["train_cutoff"] >= decision_ts).any():
                    raise DataValidationError("DL signal train_cutoff must precede the decision session")
                dl_today = dict(zip(today["symbol"], today["score"], strict=True))
        for symbol in list(scores):
            if not math.isfinite(scores[symbol]):
                del scores[symbol]
                continue
            if symbol in dl_today and math.isfinite(float(dl_today[symbol])):
                scores[symbol] = (1.0 - spec.dl_blend) * scores[symbol] + spec.dl_blend * float(dl_today[symbol])

        gate_pass = {
            symbol
            for symbol in scores
            if math.isfinite(float(close[symbol].iloc[i - 1]))
            and math.isfinite(float(sma_name[symbol].iloc[i - 1]))
            and float(close[symbol].iloc[i - 1]) > float(sma_name[symbol].iloc[i - 1])
        }
        ranked = sorted(((symbol, scores[symbol]) for symbol in gate_pass), key=lambda item: item[1], reverse=True)
        rank_of = {s: idx + 1 for idx, (s, _) in enumerate(ranked)}
        retained = sorted(
            (symbol for symbol in held_core if symbol in rank_of and rank_of[symbol] <= spec.buffer_keep),
            key=lambda symbol: rank_of[symbol],
        )[: spec.top_n]
        selected = list(retained)
        for symbol, _ in ranked:
            if symbol not in selected:
                selected.append(symbol)
            if len(selected) == spec.top_n:
                break

        vol_map = {s: float(vols[s].iloc[i - 1]) for s in selected}
        core_weights = _cap_weights(
            {s: scores[s] for s in selected}, core_budget, spec.max_single_name, vol_map, spec.vol_floor
        )
        uvxy_share = spec.uvxy_share[effective_state]
        targets: dict[str, float] = dict(core_weights)
        if vol_budget > 0:
            targets["UVXY"] = vol_budget * uvxy_share
            targets["VIXY"] = vol_budget * (1.0 - uvxy_share)
        if put_budget > 0:
            targets[SYNTHETIC_PUT] = put_budget

        def_candidates = [
            s for s in defensive
            if math.isfinite(float(close[s].iloc[i - 1]))
            and math.isfinite(float(sma_def[s].iloc[i - 1]))
            and float(close[s].iloc[i - 1]) > float(sma_def[s].iloc[i - 1])
        ]
        if not def_candidates:
            def_candidates = [s for s in ("GLD", "UUP", "XLP") if s in defensive]
        def_vol = {s: float(vols[s].iloc[i - 1]) for s in def_candidates}
        targets.update(_cap_weights({s: 1.0 for s in def_candidates}, def_budget, 1.0, def_vol, spec.vol_floor))

        targets = {s: w for s, w in targets.items() if w > 1e-6}
        gross_delta = sum(
            abs(targets.get(symbol, 0.0) - prev_weights.get(symbol, 0.0))
            for symbol in set(targets) | set(prev_weights)
        )
        if gross_delta > spec.turnover_cap and gross_delta > 0:
            scale = spec.turnover_cap / gross_delta
            blended: dict[str, float] = {}
            for symbol in set(targets) | set(prev_weights):
                weight = prev_weights.get(symbol, 0.0) + scale * (
                    targets.get(symbol, 0.0) - prev_weights.get(symbol, 0.0)
                )
                if weight > 1e-6:
                    blended[symbol] = weight
            targets = blended

        target_delta_turnover = sum(
            abs(targets.get(symbol, 0.0) - prev_weights.get(symbol, 0.0))
            for symbol in set(targets) | set(prev_weights)
        )

        # Risk-reducing sales needed to restore hard invariants take precedence over the
        # discretionary target-delta limit. Never redistribute the removed exposure.
        pre_enforcement = dict(targets)
        for symbol in tech:
            if targets.get(symbol, 0.0) > spec.max_single_name:
                targets[symbol] = spec.max_single_name
        forced_derisk = sum(
            max(pre_enforcement.get(symbol, 0.0) - targets.get(symbol, 0.0), 0.0)
            for symbol in tech
        )
        forced_derisk += _scale_sleeve_to_limit(targets, tech, core_budget)
        forced_derisk += _scale_sleeve_to_limit(targets, VOL_HEDGE, vol_budget)
        forced_derisk += _scale_sleeve_to_limit(targets, (SYNTHETIC_PUT,), put_budget)
        forced_derisk += _scale_sleeve_to_limit(targets, DEFENSIVE, def_budget)
        gross_limit = sum(spec.regime_budgets[effective_state])
        gross = sum(targets.values())
        if gross > gross_limit + 1e-12:
            gross_scale = gross_limit / gross
            forced_derisk += gross - gross_limit
            targets = {symbol: weight * gross_scale for symbol, weight in targets.items()}
        targets = {symbol: weight for symbol, weight in targets.items() if weight > 1e-6}

        actual_turnover = sum(
            abs(targets.get(symbol, 0.0) - prev_weights.get(symbol, 0.0))
            for symbol in set(targets) | set(prev_weights)
        )
        sleeve_grosses = _sleeve_grosses(targets, tech)
        sleeve_limits = {
            "core": core_budget,
            "volatility": vol_budget,
            "put": put_budget,
            "defensive": def_budget,
        }
        if sum(targets.values()) > gross_limit + 1e-9:
            raise RuntimeError("V3 gross invariant failed after transition")
        if any(targets.get(symbol, 0.0) > spec.max_single_name + 1e-9 for symbol in tech):
            raise RuntimeError("V3 single-name invariant failed after transition")
        if any(sleeve_grosses[name] > sleeve_limits[name] + 1e-9 for name in sleeve_limits):
            raise RuntimeError("V3 sleeve invariant failed after transition")
        if any(weight < -1e-12 for weight in targets.values()):
            raise RuntimeError("V3 non-negativity invariant failed after transition")

        prev_weights = dict(targets)
        held_core = {symbol for symbol in tech if targets.get(symbol, 0.0) > 1e-6}
        applied_regime = effective_state
        schedule[decision_date] = targets
        eligible_symbols = sorted(symbol for symbol in tech if bool(eligible_today.loc[symbol]))
        transition_symbols = sorted(held_core.difference(selected))
        history_row = eligibility_checks["history"].iloc[i - 1]
        price_row = eligibility_checks["price"].iloc[i - 1]
        liquidity_row = eligibility_checks["liquidity"].iloc[i - 1]
        diag_rows.append({
            "decision_session": decision_date.isoformat(),
            "execution_session": execution_ts.date().isoformat(),
            "decision_cutoff": decision_cutoff.isoformat(),
            "regime": state,
            "effective_regime": effective_state,
            "emergency": emergency,
            "n_core": len(held_core),
            "candidate_count": len(tech),
            "eligible_count": len(eligible_symbols),
            "selected_count": len(selected),
            "selection_shortfall": len(selected) < spec.universe.min_selected_names,
            "eligible_core_symbols": eligible_symbols,
            "selected_core_symbols": sorted(selected),
            "transition_core_symbols": transition_symbols,
            "target_core_symbols": sorted(held_core),
            "rejected_history": int((~history_row).sum()),
            "rejected_price": int((history_row & ~price_row).sum()),
            "rejected_liquidity": int((history_row & price_row & ~liquidity_row).sum()),
            "rejected_membership": int(sum(not membership_today[symbol] for symbol in tech)),
            "membership_uncovered": int(sum(not membership_covered[symbol] for symbol in tech)),
            "membership_mode": (
                "catalog_coverage_only"
                if membership is None
                else "bitemporal_complete"
                if all(membership_covered.values())
                else "bitemporal_incomplete"
            ),
            "availability_mode": (
                availability_evidence if normalized_available_at is not None else "unverified"
            ),
            "gross": sum(targets.values()),
            "gross_limit": gross_limit,
            "core_gross": sleeve_grosses["core"],
            "core_limit": core_budget,
            "volatility_gross": sleeve_grosses["volatility"],
            "volatility_limit": vol_budget,
            "put_gross": sleeve_grosses["put"],
            "put_limit": put_budget,
            "defensive_gross": sleeve_grosses["defensive"],
            "defensive_limit": def_budget,
            "turnover": actual_turnover,
            "turnover_limit": spec.turnover_cap,
            "target_delta_turnover": target_delta_turnover,
            "target_delta_limit": spec.turnover_cap,
            "forced_derisk_turnover": forced_derisk,
            "vix": float(vix.iloc[i - 1]),
            "vix_ratio": float(vix_ratio.iloc[i - 1]),
        })

    diagnostics = pd.DataFrame(diag_rows)
    return schedule, diagnostics


class NasdaqTechHedgeStrategy:
    """Replays a causally precomputed V3.1 target schedule."""

    def __init__(self, spec: V3Spec, schedule: dict[date, dict[str, float]], fingerprint: str) -> None:
        self.spec = spec
        self.schedule = schedule
        self.fingerprint = fingerprint

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        key = context.decision_session.date()
        targets = self.schedule.get(key)
        if targets is None:
            return StrategyDecision.hold(
                reason_codes=("hold", "outside_rebalance_schedule"),
                strategy_fingerprint=self.fingerprint,
            )
        engine_targets = {s: w for s, w in targets.items() if s != SYNTHETIC_PUT}
        put_weight = targets.get(SYNTHETIC_PUT, 0.0)
        quantum = Decimal("0.000001")
        weights = {
            symbol: Decimal(str(weight)).quantize(quantum, rounding=ROUND_DOWN)
            for symbol, weight in sorted(engine_targets.items())
        }
        weights = {symbol: weight for symbol, weight in weights.items() if weight > 0}
        return StrategyDecision.rebalance(
            weights,
            reason_codes=("rebalance", "nasdaq_tech_hedge_v3"),
            strategy_fingerprint=self.fingerprint,
            evidence={
                "target_gross": f"{sum(targets.values()):.6f}",
                "n_positions": str(len(targets)),
                "put_overlay_weight": f"{put_weight:.6f}",
            },
        )


def _json_ready(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (tuple, list)):
        return [_json_ready(item) for item in value]
    return value


def v3_fingerprint(
    spec: V3Spec,
    dl_sha: str | None = None,
    *,
    catalog_sha: str | None = None,
    universe_sha: str | None = None,
    implementation_sha: str | None = None,
    runner_sha: str | None = None,
    engine_sha: str | None = None,
) -> str:
    """Bind identity to policy, inputs, and the code that interprets them."""

    payload = {
        "spec": _json_ready(asdict(spec)),
        "dl_sha": dl_sha or "no-dl",
        "catalog_sha": catalog_sha or "catalog-unbound",
        "universe_sha": universe_sha or "universe-unbound",
        "implementation_sha": implementation_sha or "implementation-unbound",
        "runner_sha": runner_sha or "runner-unbound",
        "engine_sha": engine_sha or "engine-unbound",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:24]


def _load_update_evidence(path: Path | None, label: str) -> tuple[dict[str, Any] | None, str | None]:
    if path is None:
        return None, None
    try:
        raw = path.expanduser().read_bytes()
        payload = json.loads(raw)
    except (OSError, json.JSONDecodeError) as error:
        raise DataValidationError(f"{label} evidence cannot be read as JSON") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise DataValidationError(f"{label} evidence schema is incompatible")
    return payload, hashlib.sha256(raw).hexdigest()


def _utc_timestamp(value: object, label: str) -> pd.Timestamp:
    try:
        timestamp = pd.Timestamp(str(value))
    except (TypeError, ValueError) as error:
        raise DataValidationError(f"{label} has an invalid timestamp") from error
    if timestamp.tzinfo is None:
        raise DataValidationError(f"{label} timestamp must be timezone-aware")
    return timestamp.tz_convert("UTC")


def _date_value(value: object, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as error:
        raise DataValidationError(f"{label} has an invalid date") from error


def assess_update_readiness(
    *,
    as_of: date,
    latest_session: date,
    candidate_fingerprint: str,
    catalog_hash_bound: bool,
    adjustment_policy_bound: bool,
    availability_verified: bool,
    bitemporal_membership: bool,
    preregistration_path: Path | None = None,
    evaluation_path: Path | None = None,
    shadow_path: Path | None = None,
    max_stale_sessions: int = 5,
    minimum_shadow_sessions: int = 126,
) -> dict[str, object]:
    """Evaluate hashed evidence artifacts; callers cannot self-report passing booleans."""

    if latest_session > as_of:
        stale_sessions = -1
    else:
        stale_sessions = sum(
            session > latest_session for session in sessions_in_range(latest_session, as_of)
        )
    preregistration, preregistration_sha = _load_update_evidence(preregistration_path, "preregistration")
    evaluation, evaluation_sha = _load_update_evidence(evaluation_path, "evaluation")
    shadow, shadow_sha = _load_update_evidence(shadow_path, "shadow")

    preregistration_passed = False
    preregistration_detail = "hashed preregistration evidence is missing"
    family_size = 0
    preregistered_start: date | None = None
    guardrail = 0.05
    registered_at: pd.Timestamp | None = None
    if preregistration is not None:
        family_size = int(preregistration.get("family_size", 0))
        preregistered_start = _date_value(preregistration.get("evaluation_start"), "preregistration")
        registered_at = _utc_timestamp(preregistration.get("registered_at_utc"), "preregistration")
        guardrail = float(preregistration.get("max_drawdown_guardrail_pp", float("nan")))
        family_controlled = family_size == 1 or (
            family_size > 1
            and bool(preregistration.get("multiplicity_method"))
            and bool(preregistration.get("selection_rule"))
            and bool(preregistration.get("requires_new_confirmation_window"))
        )
        preregistration_passed = bool(
            preregistration.get("candidate_fingerprint") == candidate_fingerprint
            and preregistration.get("primary_metric") == "net_excess_return_after_costs"
            and float(preregistration.get("cost_stress_bps", 0.0)) >= 10.0
            and 0 <= guardrail <= 0.05
            and family_controlled
            and preregistered_start > V3_SELECTED_ON
            and registered_at.date() < preregistered_start
        )
        preregistration_detail = (
            f"artifact {(preregistration_sha or 'missing')[:12]}, family {family_size}"
            if preregistration_passed
            else "preregistration fields/family control are invalid"
        )

    evaluation_passed = False
    evaluation_detail = "untouched evaluation evidence is missing"
    evaluation_end: date | None = None
    if evaluation is not None and preregistration_passed and preregistration_sha is not None:
        window_start = _date_value(evaluation.get("window_start"), "evaluation")
        evaluation_end = _date_value(evaluation.get("window_end"), "evaluation")
        generated_at = _utc_timestamp(evaluation.get("generated_at_utc"), "evaluation")
        net_excess = float(evaluation.get("net_excess_return_after_costs", float("nan")))
        candidate_dd = float(evaluation.get("candidate_max_drawdown", float("nan")))
        baseline_dd = float(evaluation.get("baseline_max_drawdown", float("nan")))
        cost_excess = float(evaluation.get("slippage_10bps_net_excess_return", float("nan")))
        hard_cap_breaches = int(evaluation.get("hard_cap_breaches", -1))
        base_passed = bool(
            evaluation.get("candidate_fingerprint") == candidate_fingerprint
            and evaluation.get("preregistration_sha256") == preregistration_sha
            and window_start == preregistered_start
            and evaluation_end >= window_start
            and evaluation_end <= as_of
            and generated_at.date() >= evaluation_end
            and net_excess > 0
            and candidate_dd >= baseline_dd - guardrail
            and cost_excess > 0
            and hard_cap_breaches == 0
        )
        confirmation_passed = family_size == 1
        if family_size > 1:
            confirmation = evaluation.get("confirmation")
            if isinstance(confirmation, dict):
                confirmation_start = _date_value(confirmation.get("window_start"), "confirmation")
                confirmation_end = _date_value(confirmation.get("window_end"), "confirmation")
                confirmation_passed = bool(
                    confirmation_start > evaluation_end
                    and confirmation_end >= confirmation_start
                    and confirmation_end <= as_of
                    and float(confirmation.get("net_excess_return_after_costs", float("nan"))) > 0
                    and float(confirmation.get("slippage_10bps_net_excess_return", float("nan"))) > 0
                    and float(confirmation.get("candidate_max_drawdown", float("nan")))
                    >= float(confirmation.get("baseline_max_drawdown", float("nan"))) - guardrail
                    and int(confirmation.get("hard_cap_breaches", -1)) == 0
                )
                if confirmation_passed:
                    evaluation_end = confirmation_end
        evaluation_passed = base_passed and confirmation_passed
        evaluation_detail = (
            f"artifact {(evaluation_sha or 'missing')[:12]} passed declared thresholds"
            if evaluation_passed
            else "evaluation window, cost, drawdown, cap, or confirmation threshold failed"
        )

    shadow_passed = False
    shadow_detail = "forward-shadow evidence is missing"
    if shadow is not None and evaluation_passed and evaluation_sha is not None and evaluation_end is not None:
        shadow_start = _date_value(shadow.get("window_start"), "shadow")
        shadow_end = _date_value(shadow.get("window_end"), "shadow")
        shadow_generated = _utc_timestamp(shadow.get("generated_at_utc"), "shadow")
        reported_shadow_sessions = int(shadow.get("sessions", -1))
        shadow_sessions = len(sessions_in_range(shadow_start, shadow_end))
        violations = int(shadow.get("violation_count", -1))
        shadow_passed = bool(
            shadow.get("candidate_fingerprint") == candidate_fingerprint
            and shadow.get("evaluation_sha256") == evaluation_sha
            and shadow_start > evaluation_end
            and shadow_end >= shadow_start
            and shadow_end <= as_of
            and shadow_generated.date() >= shadow_end
            and shadow_sessions >= minimum_shadow_sessions
            and reported_shadow_sessions == shadow_sessions
            and violations == 0
        )
        shadow_detail = (
            f"artifact {(shadow_sha or 'missing')[:12]}, "
            f"{shadow_sessions}/{minimum_shadow_sessions} sessions, {violations} violations"
        )

    gates = [
        {
            "id": "data",
            "label": "Fresh, bound data",
            "passed": (
                0 <= stale_sessions <= max_stale_sessions
                and catalog_hash_bound
                and adjustment_policy_bound
                and availability_verified
            ),
            "detail": f"catalog is {stale_sessions} expected XNYS sessions stale",
        },
        {
            "id": "universe",
            "label": "Point-in-time universe",
            "passed": bitemporal_membership,
            "detail": "effective and known-at membership evidence required",
        },
        {
            "id": "preregistration",
            "label": "Single preregistered challenger",
            "passed": preregistration_passed,
            "detail": preregistration_detail,
        },
        {
            "id": "independent_anchor",
            "label": "Independent time anchor",
            "passed": False,
            "detail": (
                "local JSON hashes cannot prove when evidence was registered; "
                "an external append-only or signed timestamp registry is not configured"
            ),
        },
        {
            "id": "evaluation",
            "label": "Untouched, cost-stressed evaluation",
            "passed": evaluation_passed,
            "detail": evaluation_detail,
        },
        {
            "id": "shadow",
            "label": "Forward shadow",
            "passed": shadow_passed,
            "detail": shadow_detail,
        },
    ]
    passed = all(bool(gate["passed"]) for gate in gates)
    first_failure = next((str(gate["id"]) for gate in gates if not gate["passed"]), None)
    return {
        "status": "eligible_for_human_promotion_review" if passed else "research_only",
        "next_gate": first_failure,
        "all_gates_passed": passed,
        "auto_promote": False,
        "historical_result_eligible_for_promotion": False,
        "gates": gates,
    }


def put_overlay_factor(
    put_index_close: pd.Series,
    schedule: dict[date, dict[str, float]],
    sessions: pd.DatetimeIndex,
) -> pd.Series:
    """Daily equity multiplier compounding the put sleeve allocated from the schedule.

    The synthetic put is a returns overlay, not an engine-traded symbol: each session
    carries the put budget from the latest schedule entry (decision session < session),
    and the overlay compounds ``1 + weight * daily_put_return``.
    """
    put_ret = put_index_close.pct_change(fill_method=None).fillna(0.0)
    weight_values: list[float] = []
    current = 0.0
    schedule_by_exec = sorted(schedule.items())
    pointer = 0
    for session in sessions:
        while pointer < len(schedule_by_exec) and pd.Timestamp(schedule_by_exec[pointer][0], tz="UTC") < session:
            current = schedule_by_exec[pointer][1].get(SYNTHETIC_PUT, 0.0)
            pointer += 1
        weight_values.append(current)
    weights = pd.Series(weight_values, index=sessions, dtype=float)
    overlay_ret = weights * put_ret.reindex(sessions).fillna(0.0)
    return (1.0 + overlay_ret).cumprod()
