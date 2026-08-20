#!/usr/bin/env python3
"""Run the V3.1 dynamic no-put replay, or an explicitly isolated scenario replay."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import asdict, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from quant_trading.research.backtest import DailyEventBacktester, StrategyContext, StrategyDecision  # noqa: E402
from quant_trading.strategy.v3 import (  # noqa: E402
    SYNTHETIC_PUT,
    V3Spec,
    assess_update_readiness,
    build_synthetic_put,
    build_target_schedule,
    legacy_v3_spec,
    put_overlay_factor,
    v3_fingerprint,
)

DATA_DIR = REPO / "data" / "yfinance_daily_v3"
INITIAL_CAPITAL = 100_000.0
DEFAULT_ARTIFACT = REPO / "data" / "strategy-v3-1-dynamic.json"
SCENARIO_ARTIFACT = REPO / "data" / "strategy-v3-1-synthetic-scenario.json"
LEGACY_ARTIFACT = REPO / "data" / "strategy-v3-legacy-replay.json"


def _json_default(value: object) -> object:
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"cannot serialize {type(value).__name__}")


def load_catalog() -> tuple[pd.DataFrame, dict]:
    version_dirs = sorted(DATA_DIR.iterdir())
    if not version_dirs:
        raise SystemExit("no V3 catalog found; run fetch_v3_data.py first")
    vdir = version_dirs[-1]
    manifest = json.loads((vdir / "manifest.json").read_text())
    bars = pd.read_parquet(vdir / "bars.parquet")
    payload = (vdir / "bars.parquet").read_bytes()
    if hashlib.sha256(payload).hexdigest() != manifest["parquet_sha256"]:
        raise SystemExit("catalog parquet hash mismatch; refusing to run")
    return bars, manifest


def merge_put(bars: pd.DataFrame) -> pd.DataFrame:
    close = bars.pivot(index="session", columns="symbol", values="close")
    open_ = bars.pivot(index="session", columns="symbol", values="open")
    put = build_synthetic_put(close, open_)
    put_rows = pd.DataFrame({
        "session": put.index,
        "symbol": SYNTHETIC_PUT,
        "open": put["open"].round(6).to_numpy(),
        "close": put["close"].round(6).to_numpy(),
        "volume": 0.0,
        "available_at": put.index + pd.Timedelta(hours=23, minutes=59),
    })
    merged = pd.concat([bars, put_rows], ignore_index=True, sort=False)
    merged["session"] = merged["session"].astype("datetime64[ms, UTC]")
    merged["available_at"] = merged["available_at"].astype("datetime64[us, UTC]")
    return merged.sort_values(["session", "symbol"]).reset_index(drop=True)


class FixedWeightStrategy:
    def __init__(self, weights: dict[str, float], fingerprint: str, cadence: str = "monthly") -> None:
        self.weights = {s: Decimal(str(round(w, 6))) for s, w in weights.items()}
        self.fingerprint = fingerprint
        self.cadence = cadence
        self._last_key: object = None

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        ts = context.execution_session
        key = (ts.year, ts.month) if self.cadence == "monthly" else (ts.isocalendar()[0], ts.isocalendar()[1])
        if key == self._last_key:
            return StrategyDecision.hold(reason_codes=("hold", "fixed_weight"), strategy_fingerprint=self.fingerprint)
        self._last_key = key
        return StrategyDecision.rebalance(
            self.weights, reason_codes=("rebalance", "fixed_weight"), strategy_fingerprint=self.fingerprint
        )


def run_backtest(
    bars: pd.DataFrame,
    strategy,
    symbols: tuple[str, ...],
    *,
    commission_minimum: Decimal = Decimal("1"),
    slippage: Decimal = Decimal("5"),
    partial_symbols: tuple[str, ...] = (),
):
    engine = DailyEventBacktester(
        initial_capital=Decimal(str(INITIAL_CAPITAL)),
        slippage_bps=slippage,
        commission_per_share=Decimal("0.005"),
        commission_minimum=commission_minimum,
    )
    return engine.run(
        bars,
        strategy,
        expected_symbols=symbols,
        allow_partial_symbols=partial_symbols,
    )


def path_metrics(
    equity: pd.DataFrame,
    qqq_close: pd.Series,
    eval_start: date,
    label: str,
    role: str,
) -> dict:
    value = equity["portfolio_value"].astype(float)
    value = value[value.index >= pd.Timestamp(eval_start, tz="UTC")]
    rets = value.pct_change(fill_method=None).dropna()
    n = len(rets)
    total = float(value.iloc[-1] / value.iloc[0] - 1.0)
    cagr = float((value.iloc[-1] / value.iloc[0]) ** (252.0 / n) - 1.0)
    sharpe = float(rets.mean() / rets.std(ddof=1) * math.sqrt(252)) if rets.std(ddof=1) > 0 else float("nan")
    downside = rets[rets < 0]
    sortino = float(rets.mean() / downside.std(ddof=1) * math.sqrt(252)) if len(downside) > 2 else float("nan")
    cumulative = (1 + rets).cumprod()
    max_dd = float((cumulative / cumulative.cummax() - 1.0).min())
    qqq = qqq_close.reindex(rets.index).pct_change(fill_method=None).dropna()
    aligned = pd.concat([rets, qqq], axis=1, keys=("p", "q"), sort=False).dropna()
    corr = float(aligned["p"].corr(aligned["q"]))
    beta = float(aligned["p"].cov(aligned["q"]) / aligned["q"].var(ddof=1))
    up = aligned[aligned["q"] > 0]
    down = aligned[aligned["q"] < 0]
    up_capture = float(up["p"].mean() / up["q"].mean()) if len(up) and up["q"].mean() != 0 else float("nan")
    down_capture = float(down["p"].mean() / down["q"].mean()) if len(down) and down["q"].mean() != 0 else float("nan")
    diff = aligned["p"] - aligned["q"]
    info_ratio = float(diff.mean() / diff.std(ddof=1) * math.sqrt(252)) if diff.std(ddof=1) > 0 else float("nan")
    turnover = float(equity.loc[value.index, "turnover"].sum()) if "turnover" in equity else float("nan")
    costs = float(equity.loc[value.index, "transaction_costs"].sum()) if "transaction_costs" in equity else float("nan")
    return {
        "label": label,
        "role": role,
        "sessions": n,
        "net_return": round(total, 4),
        "cagr": round(cagr, 4),
        "sharpe": round(sharpe, 3),
        "sortino": round(sortino, 3),
        "max_drawdown": round(max_dd, 4),
        "qqq_correlation": round(corr, 3),
        "qqq_beta": round(beta, 3),
        "up_capture": round(up_capture, 3),
        "down_capture": round(down_capture, 3),
        "information_ratio_vs_qqq": round(info_ratio, 3),
        "turnover": round(turnover, 2),
        "transaction_costs": round(costs, 2),
    }


def regime_attribution(
    equity: pd.DataFrame,
    close: pd.DataFrame,
    diagnostics: pd.DataFrame,
    eval_start: date,
) -> dict:
    """Attribute returns to the regime actually applied from each execution session."""

    applied = pd.Series(dtype=object)
    if not diagnostics.empty:
        index = pd.to_datetime(diagnostics["execution_session"], utc=True)
        applied = pd.Series(diagnostics["effective_regime"].to_numpy(), index=index, dtype=object)
    value = equity["portfolio_value"].astype(float)
    value = value[value.index >= pd.Timestamp(eval_start, tz="UTC")]
    rets = value.pct_change(fill_method=None).dropna()
    qqq = close["QQQ"].reindex(rets.index).pct_change(fill_method=None)
    applied = applied.reindex(rets.index).ffill()
    out = {}
    for name in ("risk_on", "neutral", "risk_off", "crisis"):
        mask = applied == name
        if int(mask.sum()) < 5:
            continue
        pr = rets[mask]
        qr = qqq[mask].dropna()
        out[name] = {
            "sessions": int(mask.sum()),
            "strategy_cum": round(float((1 + pr).prod() - 1), 4),
            "qqq_cum": round(float((1 + qr).prod() - 1), 4),
            "excess_cum": round(float((1 + pr).prod() - (1 + qr).prod()), 4),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--signals",
        type=Path,
        default=None,
        help="DL signals CSV with session,symbol,score,generated_at,train_cutoff",
    )
    parser.add_argument("--membership-events", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--tag", default="dynamic-pruned")
    parser.add_argument("--legacy-v3", action="store_true", help="replay the frozen V3.0 policy controls")
    parser.add_argument(
        "--synthetic-put-scenario",
        action="store_true",
        help="opt-in theoretical scenario; artifact is ineligible for promotion",
    )
    parser.add_argument("--no-min-commission", action="store_true")
    parser.add_argument("--top-n", type=int, default=None)
    parser.add_argument("--buffer-keep", type=int, default=None)
    parser.add_argument("--dl-blend", type=float, default=None)
    parser.add_argument("--turnover-cap", type=float, default=None)
    parser.add_argument("--core-on", type=float, default=None, help="risk_on core budget")
    parser.add_argument("--core-neutral", type=float, default=None)
    parser.add_argument("--core-off", type=float, default=None)
    parser.add_argument("--vix-stress", type=float, default=None)
    parser.add_argument("--vix-crisis", type=float, default=None)
    parser.add_argument("--qqq-trend-ma", type=int, default=None)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--cadence", choices=["weekly", "semiweekly", "monthly"], default="weekly")
    parser.add_argument("--slippage-bps", type=float, default=5.0)
    parser.add_argument("--hedge-scale", type=float, default=1.0)
    parser.add_argument("--preregistration-evidence", type=Path, default=None)
    parser.add_argument("--evaluation-evidence", type=Path, default=None)
    parser.add_argument("--shadow-evidence", type=Path, default=None)
    args = parser.parse_args()

    parameter_ablation = bool(
        args.no_min_commission
        or args.top_n is not None
        or args.buffer_keep is not None
        or args.dl_blend is not None
        or args.turnover_cap is not None
        or args.core_on is not None
        or args.core_neutral is not None
        or args.core_off is not None
        or args.vix_stress is not None
        or args.vix_crisis is not None
        or args.qqq_trend_ma is not None
        or args.cadence != "weekly"
        or args.slippage_bps != 5.0
        or args.hedge_scale != 1.0
    )
    canonical_default_run = not args.synthetic_put_scenario and not args.legacy_v3 and not parameter_ablation

    if args.out is None:
        if args.synthetic_put_scenario:
            args.out = SCENARIO_ARTIFACT
        elif args.legacy_v3:
            args.out = LEGACY_ARTIFACT
        elif parameter_ablation:
            args.out = REPO / "data" / f"strategy-v3-1-ablation-{args.tag}.json"
        else:
            args.out = DEFAULT_ARTIFACT
    if not canonical_default_run and args.out.resolve() == DEFAULT_ARTIFACT.resolve():
        parser.error("scenario/legacy/ablation replay cannot overwrite the default V3.1 artifact")
    if not 0.0 <= args.hedge_scale <= 2.0:
        parser.error("--hedge-scale must be between 0 and 2")

    bars, manifest = load_catalog()
    print(
        f"catalog {manifest['data_version']} rows={manifest['row_count']} "
        f"symbols={len(manifest['expected_symbols'])}"
    )
    close = bars.pivot(index="session", columns="symbol", values="close")
    open_ = bars.pivot(index="session", columns="symbol", values="open")
    volume = bars.pivot(index="session", columns="symbol", values="volume")
    available_at = bars.pivot(index="session", columns="symbol", values="available_at")
    core_candidates = tuple(manifest.get("sleeves", {}).get("tech_core", []))
    if not core_candidates:
        raise SystemExit("catalog manifest has no declared tech_core equity candidates")
    print(f"dynamic candidate coverage: {len(core_candidates)} catalog-declared equities")

    dl_signals = None
    dl_sha = None
    if args.signals and not args.signals.exists():
        raise SystemExit(f"DL signals file does not exist: {args.signals}")
    if args.signals:
        dl_signals = pd.read_csv(args.signals)
        dl_sha = hashlib.sha256(args.signals.read_bytes()).hexdigest()
        print(f"DL signals loaded: {len(dl_signals)} rows from {args.signals.name}")

    membership_events = None
    membership_sha = None
    if args.membership_events:
        membership_events = pd.read_csv(args.membership_events)
        membership_sha = hashlib.sha256(args.membership_events.read_bytes()).hexdigest()

    spec = legacy_v3_spec() if args.legacy_v3 else V3Spec()
    if args.cadence == "semiweekly":
        spec = replace(spec, rebalance_weekdays=(1, 4), monthly_cadence=False)
    elif args.cadence == "monthly":
        spec = replace(spec, rebalance_weekdays=(4,), monthly_cadence=True)
    else:
        spec = replace(spec, rebalance_weekdays=(4,), monthly_cadence=False)
    if not args.synthetic_put_scenario:
        spec = replace(
            spec,
            regime_budgets={
                state: (core, vol, 0.0, defensive)
                for state, (core, vol, _put, defensive) in spec.regime_budgets.items()
            },
        )
    elif not args.legacy_v3:
        legacy_put = {state: values[2] for state, values in legacy_v3_spec().regime_budgets.items()}
        spec = replace(
            spec,
            regime_budgets={
                state: (core, vol, legacy_put[state], defensive)
                for state, (core, vol, _put, defensive) in spec.regime_budgets.items()
            },
        )
    if args.hedge_scale != 1.0:
        spec = replace(
            spec,
            regime_budgets={
                state: (core, vol * args.hedge_scale, put, defensive * args.hedge_scale)
                for state, (core, vol, put, defensive) in spec.regime_budgets.items()
            },
        )
    if args.top_n is not None:
        spec = replace(spec, top_n=args.top_n)
    if args.buffer_keep is not None:
        spec = replace(spec, buffer_keep=args.buffer_keep)
    if args.dl_blend is not None:
        spec = replace(spec, dl_blend=args.dl_blend)
    if args.turnover_cap is not None:
        spec = replace(spec, turnover_cap=args.turnover_cap)
    if args.vix_stress is not None:
        spec = replace(spec, vix_stress=args.vix_stress)
    if args.vix_crisis is not None:
        spec = replace(spec, vix_crisis=args.vix_crisis)
    if args.qqq_trend_ma is not None:
        spec = replace(spec, qqq_trend_ma=args.qqq_trend_ma)
    if any(value is not None for value in (args.core_on, args.core_neutral, args.core_off)):
        budgets = dict(spec.regime_budgets)
        for key, override in (("risk_on", args.core_on), ("neutral", args.core_neutral), ("risk_off", args.core_off)):
            if override is not None:
                core, vol, put, defensive = budgets[key]
                defensive = min(defensive, max(0.99 - override - vol - put, 0.0))
                budgets[key] = (override, vol, put, defensive)
        spec = replace(spec, regime_budgets=budgets)
    invalid_budgets = {
        state: values
        for state, values in spec.regime_budgets.items()
        if any(value < 0 for value in values) or sum(values) > 1.0 + 1e-12
    }
    if invalid_budgets:
        parser.error(f"regime budgets must be non-negative and sum to at most 1: {invalid_budgets}")
    universe_payload = {
        "candidates": sorted(core_candidates),
        "membership_sha256": membership_sha or "missing-bitemporal-membership",
        "partial_equity_symbols": sorted(manifest.get("partial_equity_symbols", [])),
    }
    universe_sha = hashlib.sha256(
        json.dumps(universe_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    availability_evidence = (
        "observed"
        if manifest.get("provenance", {}).get("availability_evidence") == "provider_vintage_observed"
        else "assumed_eod"
    )
    schedule, diagnostics = build_target_schedule(
        close,
        open_,
        spec,
        volume=volume,
        available_at=available_at,
        core_candidates=core_candidates,
        membership_events=membership_events,
        dl_signals=dl_signals,
        availability_evidence=availability_evidence,
    )
    code_paths = {
        "strategy_implementation_sha256": REPO / "src" / "quant_trading" / "strategy" / "v3.py",
        "research_runner_sha256": Path(__file__).resolve(),
        "backtest_engine_sha256": REPO / "src" / "quant_trading" / "research" / "backtest.py",
    }
    code_hashes = {
        name: hashlib.sha256(path.read_bytes()).hexdigest()
        for name, path in code_paths.items()
    }
    fingerprint_hash = v3_fingerprint(
        spec,
        dl_sha,
        catalog_sha=manifest["parquet_sha256"],
        universe_sha=universe_sha,
        implementation_sha=code_hashes["strategy_implementation_sha256"],
        runner_sha=code_hashes["research_runner_sha256"],
        engine_sha=code_hashes["backtest_engine_sha256"],
    )
    fingerprint = f"v3-{args.tag}-{fingerprint_hash}"
    print(f"schedule: {len(schedule)} rebalance decisions; fingerprint {fingerprint}")
    if len(diagnostics):
        print(diagnostics["effective_regime"].value_counts().to_dict())

    from quant_trading.strategy.v3 import NasdaqTechHedgeStrategy

    strategy = NasdaqTechHedgeStrategy(spec, schedule, fingerprint)
    minimum = Decimal("0") if args.no_min_commission else Decimal("1")
    engine_symbols = tuple(sorted(manifest["expected_symbols"]))
    result = run_backtest(
        bars,
        strategy,
        engine_symbols,
        commission_minimum=minimum,
        slippage=Decimal(str(args.slippage_bps)),
        partial_symbols=tuple(manifest.get("partial_equity_symbols", [])),
    )

    combined = result.equity_curve.copy()
    overlay: pd.Series | None = None
    if args.synthetic_put_scenario:
        put_index = build_synthetic_put(close, open_)["close"]
        overlay = put_overlay_factor(put_index, schedule, result.equity_curve.index)
        combined["portfolio_value"] = combined["portfolio_value"] * overlay.to_numpy()
    metric_role = "candidate" if canonical_default_run else "scenario_control"
    metrics = path_metrics(combined, close["QQQ"], spec.eval_start, f"v3-{args.tag}", metric_role)
    metrics_engine_only = path_metrics(
        result.equity_curve,
        close["QQQ"],
        spec.eval_start,
        f"v3-{args.tag}-no-put",
        "scenario_control",
    )
    attribution = regime_attribution(combined, close, diagnostics, spec.eval_start)

    qqq100 = run_backtest(
        bars,
        FixedWeightStrategy({"QQQ": 0.99}, "qqq-100-v1"),
        engine_symbols,
        commission_minimum=minimum,
        slippage=Decimal(str(args.slippage_bps)),
        partial_symbols=tuple(manifest.get("partial_equity_symbols", [])),
    )
    qqq60 = run_backtest(
        bars,
        FixedWeightStrategy({"QQQ": 0.6}, "qqq-60-v1"),
        engine_symbols,
        commission_minimum=minimum,
        slippage=Decimal(str(args.slippage_bps)),
        partial_symbols=tuple(manifest.get("partial_equity_symbols", [])),
    )
    m_qqq100 = path_metrics(qqq100.equity_curve, close["QQQ"], spec.eval_start, "qqq-100", "benchmark")
    m_qqq60 = path_metrics(qqq60.equity_curve, close["QQQ"], spec.eval_start, "qqq-60", "benchmark")

    rows = [metrics]
    if args.synthetic_put_scenario:
        rows.append(metrics_engine_only)
    rows.extend((m_qqq100, m_qqq60))
    header = [
        "path", "net", "cagr", "sharpe", "sortino", "maxDD", "corrQQQ",
        "beta", "upCap", "dnCap", "IR", "TO", "costs",
    ]
    print()
    print(" | ".join(header))
    for m in rows:
        print(" | ".join(str(x) for x in [
            m["label"], m["net_return"], m["cagr"], m["sharpe"], m["sortino"], m["max_drawdown"],
            m["qqq_correlation"], m["qqq_beta"], m["up_capture"], m["down_capture"],
            m["information_ratio_vs_qqq"], m["turnover"], m["transaction_costs"],
        ]))

    sleeves = sleeve_attribution(
        result.net_contributions,
        result.equity_curve,
        overlay,
        spec.eval_start,
        core_candidates,
    )
    qqq_rets = close["QQQ"].pct_change(fill_method=None)
    cand_rets = combined["portfolio_value"].pct_change(fill_method=None)
    bootstrap = paired_bootstrap(cand_rets, qqq_rets, spec.eval_start)
    periods = {
        "crash_recovery_2020": (date(2020, 2, 3), date(2020, 12, 31)),
        "bull_2021": (date(2021, 1, 1), date(2021, 12, 31)),
        "bear_2022": (date(2022, 1, 1), date(2022, 12, 31)),
        "ai_bull_2023_2026": (date(2023, 1, 1), date(2026, 7, 31)),
        "tariff_stress_2025": (date(2025, 2, 19), date(2025, 4, 30)),
    }
    subperiods = subperiod_table(combined, close["QQQ"], periods)

    latest_selection = {}
    selection_history: list[dict[str, object]] = []
    selection_columns = [
        "decision_session",
        "execution_session",
        "decision_cutoff",
        "effective_regime",
        "candidate_count",
        "eligible_count",
        "selected_count",
        "selection_shortfall",
        "eligible_core_symbols",
        "selected_core_symbols",
        "transition_core_symbols",
        "target_core_symbols",
        "rejected_history",
        "rejected_price",
        "rejected_liquidity",
        "rejected_membership",
        "membership_uncovered",
        "membership_mode",
        "availability_mode",
        "gross",
        "gross_limit",
        "core_gross",
        "core_limit",
        "volatility_gross",
        "volatility_limit",
        "put_gross",
        "put_limit",
        "defensive_gross",
        "defensive_limit",
        "turnover",
        "turnover_limit",
        "target_delta_turnover",
        "target_delta_limit",
        "forced_derisk_turnover",
    ]
    if not diagnostics.empty:
        raw_history = diagnostics.loc[:, selection_columns].tail(12).to_dict(orient="records")
        selection_history = json.loads(json.dumps(raw_history, default=_json_default))
        latest_selection = selection_history[-1]
    hard_cap_breaches = 0
    for weights in schedule.values():
        state_breaches = any(weights.get(symbol, 0.0) > spec.max_single_name + 1e-9 for symbol in core_candidates)
        state_breaches = state_breaches or any(weight < -1e-12 for weight in weights.values())
        if state_breaches:
            hard_cap_breaches += 1
    if not diagnostics.empty:
        sleeve_breach = (
            diagnostics["gross"].gt(diagnostics["gross_limit"] + 1e-9)
            | diagnostics["core_gross"].gt(diagnostics["core_limit"] + 1e-9)
            | diagnostics["volatility_gross"].gt(diagnostics["volatility_limit"] + 1e-9)
            | diagnostics["put_gross"].gt(diagnostics["put_limit"] + 1e-9)
            | diagnostics["defensive_gross"].gt(diagnostics["defensive_limit"] + 1e-9)
        )
        hard_cap_breaches += int(sleeve_breach.sum())
    engine_cap_breaches = 0
    diagnostic_by_execution = (
        diagnostics.set_index("execution_session") if not diagnostics.empty else pd.DataFrame()
    )
    for execution_session, decision in result.decisions_by_execution_session.items():
        if decision.action != "rebalance":
            continue
        execution_key = execution_session.date().isoformat()
        if execution_key not in diagnostic_by_execution.index:
            continue
        weights = {symbol: float(weight) for symbol, weight in decision.weight_map().items()}
        diagnostic = diagnostic_by_execution.loc[execution_key]
        engine_breach = any(
            weights.get(symbol, 0.0) > spec.max_single_name + 1e-12
            for symbol in core_candidates
        )
        engine_breach = engine_breach or (
            sum(weights.get(symbol, 0.0) for symbol in core_candidates)
            > float(diagnostic["core_limit"]) + 1e-12
        )
        engine_breach = engine_breach or (
            sum(weights.get(symbol, 0.0) for symbol in ("VIXY", "UVXY", "VXX"))
            > float(diagnostic["volatility_limit"]) + 1e-12
        )
        engine_breach = engine_breach or (
            sum(weights.get(symbol, 0.0) for symbol in ("GLD", "TLT", "IEF", "UUP", "XLP", "XLU", "XLV"))
            > float(diagnostic["defensive_limit"]) + 1e-12
        )
        engine_breach = engine_breach or sum(weights.values()) > float(diagnostic["gross_limit"]) + 1e-12
        engine_cap_breaches += int(engine_breach)
    hard_cap_breaches += engine_cap_breaches
    membership_complete = bool(
        membership_events is not None
        and not diagnostics.empty
        and diagnostics["membership_uncovered"].eq(0).all()
    )
    update_readiness = assess_update_readiness(
        as_of=date.today(),
        latest_session=date.fromisoformat(manifest["last_session"]),
        candidate_fingerprint=fingerprint,
        catalog_hash_bound=bool(manifest.get("parquet_sha256")),
        adjustment_policy_bound="auto_adjusted" in str(manifest.get("provenance", {}).get("source", "")),
        availability_verified=bool(not diagnostics.empty and diagnostics["availability_mode"].eq("observed").all()),
        bitemporal_membership=membership_complete,
        preregistration_path=args.preregistration_evidence,
        evaluation_path=args.evaluation_evidence,
        shadow_path=args.shadow_evidence,
    )

    artifact = {
        "schema_version": 2,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tag": args.tag,
        "strategy_id": spec.strategy_id,
        "research_status": (
            "research_challenger"
            if canonical_default_run
            else "scenario_only"
            if args.synthetic_put_scenario
            else "ablation_only"
        ),
        "catalog": manifest["data_version"],
        "catalog_sha256": manifest["parquet_sha256"],
        "universe_sha256": universe_sha,
        "code_hashes": code_hashes,
        "fingerprint": fingerprint,
        "dl_signals_sha256": dl_sha,
        "synthetic_put": {
            "enabled": args.synthetic_put_scenario,
            "constructed_in_default_path": False,
            "promotion_eligible": False,
            "limitation": "Black-Scholes scenario without executable option-chain quotes",
        },
        "universe": {
            "policy": "dynamic_catalog_candidates_with_bitemporal_gate",
            "candidate_symbols": sorted(core_candidates),
            "candidate_count": len(core_candidates),
            "membership_mode": (
                "bitemporal_complete"
                if membership_complete
                else "bitemporal_incomplete"
                if membership_events is not None
                else "catalog_coverage_only"
            ),
            "membership_sha256": membership_sha,
            "survivorship_bias_removed": membership_complete,
            "selection_rules": asdict(spec.universe),
        },
        "spec": asdict(spec),
        "rebalance_count": len(schedule),
        "regime_counts": diagnostics["effective_regime"].value_counts().to_dict() if len(diagnostics) else {},
        "selection": {
            "latest": latest_selection,
            "recent": selection_history,
            "shortfall_decisions": int(diagnostics["selection_shortfall"].sum()) if len(diagnostics) else 0,
            "hard_cap_breaches": hard_cap_breaches,
            "engine_cap_breaches": engine_cap_breaches,
        },
        "update_readiness": update_readiness,
        "audit": {
            "decision": "retain as research challenger; not eligible for promotion",
            "fixed_findings": [
                "hard single-name cap",
                "hard sleeve and gross caps",
                "monthly cadence",
                "full fingerprint",
                "applied regime attribution",
            ],
            "open_limits": [
                "historical membership coverage is incomplete",
                "yfinance availability is an assumed EOD timestamp, not provider-vintage proof",
                "in-sample policy choice",
                "no forward shadow",
            ],
        },
        "metrics": rows,
        "overlay_final_factor": round(float(overlay.iloc[-1]), 4) if overlay is not None else None,
        "sleeve_attribution": sleeves,
        "bootstrap_vs_qqq": bootstrap,
        "subperiods": subperiods,
        "regime_attribution": attribution,
        "equity_curve": {
            ts.date().isoformat(): round(float(v), 2)
            for ts, v in combined["portfolio_value"].items()
        },
        "qqq_100_curve": {
            ts.date().isoformat(): round(float(v), 2)
            for ts, v in qqq100.equity_curve["portfolio_value"].items()
        },
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(artifact, indent=1, default=_json_default))
    print(f"\nwrote {args.out}")
    print("sleeve attribution (x initial capital):", json.dumps(sleeves))
    print("bootstrap vs QQQ:", json.dumps(bootstrap))
    for name, row in subperiods.items():
        print(f"  {name}: strat {row['strategy']:+.2%} qqq {row['qqq']:+.2%} excess {row['excess']:+.2%}")



def sleeve_attribution(
    contributions: pd.DataFrame,
    equity: pd.DataFrame,
    overlay: pd.Series | None,
    eval_start: date,
    core_candidates: tuple[str, ...],
) -> dict:
    from quant_trading.strategy.v3 import DEFENSIVE, VOL_HEDGE

    contrib = contributions[contributions.index >= pd.Timestamp(eval_start, tz="UTC")].astype(float)
    value = equity["portfolio_value"]
    value = value[value.index >= pd.Timestamp(eval_start, tz="UTC")]
    base = float(value.iloc[0])
    groups = {
        "tech_core": [s for s in core_candidates if s in contrib.columns],
        "volatility_hedge": [s for s in VOL_HEDGE if s in contrib.columns],
        "defensive_hedge": [s for s in DEFENSIVE if s in contrib.columns],
    }
    out: dict[str, object] = {}
    accounted = pd.Series(0.0, index=contrib.index)
    for name, symbols in groups.items():
        total = float(contrib[symbols].sum().sum())
        out[name] = round(total / base, 4)
        accounted += contrib[symbols].sum(axis=1)
    costs = float(equity.loc[value.index, "transaction_costs"].sum())
    residual = float((value.iloc[-1] - value.iloc[0]) - accounted.sum())
    out["cash_costs_residual"] = round(residual / base, 4)
    out["transaction_costs"] = round(-costs / base, 4)
    out["put_overlay_factor_gain"] = None
    if overlay is not None:
        put_factor_total = float(overlay.loc[value.index].iloc[-1] / overlay.loc[value.index].iloc[0] - 1.0)
        out["put_overlay_factor_gain"] = round(put_factor_total, 4)
    return out


def paired_bootstrap(candidate: pd.Series, qqq: pd.Series, eval_start: date, *,
                     block: int = 20, draws: int = 10_000, seed: int = 20260802) -> dict:
    rng = np.random.default_rng(seed)
    pair = pd.concat([candidate, qqq], axis=1, keys=("c", "q"), sort=False).dropna()
    pair = pair[pair.index >= pd.Timestamp(eval_start, tz="UTC")]
    diff = pair["c"].to_numpy() - pair["q"].to_numpy()
    n = len(diff)
    obs_mean = float(diff.mean())
    obs_sharpe_c = float(pair["c"].mean() / pair["c"].std(ddof=1) * math.sqrt(252))
    obs_sharpe_q = float(pair["q"].mean() / pair["q"].std(ddof=1) * math.sqrt(252))
    blocks = n // block
    means = np.empty(draws)
    for draw_index in range(draws):
        starts = rng.integers(0, n - block, size=blocks)
        idx = (starts[:, None] + np.arange(block)).ravel()
        means[draw_index] = diff[idx].mean()
    ann_diff = means * 252
    lo, hi = np.quantile(ann_diff, (0.025, 0.975))
    return {
        "observed_annual_excess": round(obs_mean * 252, 4),
        "ci_95_annual_excess": [round(float(lo), 4), round(float(hi), 4)],
        "p_excess_positive": round(float((ann_diff > 0).mean()), 4),
        "sharpe_candidate": round(obs_sharpe_c, 3),
        "sharpe_qqq": round(obs_sharpe_q, 3),
        "draws": draws,
        "block_sessions": block,
    }


def subperiod_table(equity: pd.DataFrame, qqq_close: pd.Series, periods: dict[str, tuple[date, date]]) -> dict:
    value = equity["portfolio_value"].astype(float)
    rets = value.pct_change(fill_method=None)
    qqq_rets = qqq_close.pct_change(fill_method=None)
    out = {}
    for name, (start, end) in periods.items():
        window = rets.loc[pd.Timestamp(start, tz="UTC"):pd.Timestamp(end, tz="UTC")].dropna()
        qw = qqq_rets.reindex(window.index).dropna()
        if len(window) < 10:
            continue
        strat_cum = float((1 + window).prod() - 1)
        qqq_cum = float((1 + qw).prod() - 1)
        vol = float(window.std(ddof=1) * math.sqrt(252))
        out[name] = {
            "sessions": len(window),
            "strategy": round(strat_cum, 4),
            "qqq": round(qqq_cum, 4),
            "excess": round(strat_cum - qqq_cum, 4),
            "strategy_ann_vol": round(vol, 4),
        }
    return out

if __name__ == "__main__":
    main()
