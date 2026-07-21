#!/usr/bin/env python3
"""Multi-horizon research replay for the full-activation offensive profile."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant_trading.config import Settings
from quant_trading.data.catalog import LocalDataCatalog
from quant_trading.data.validation import require_all_sessions_complete
from quant_trading.research.backtest import DailyEventBacktester, StrategyContext, StrategyDecision
from quant_trading.strategy.v2 import (
    DiversifiedRiskSpec,
    DiversifiedRiskStrategy,
    full_activation_spec,
    strategy_fingerprint,
    universe_symbols,
)

DEFAULT_DATASET = "alpaca_daily_iex_all_eod"
DEFAULT_DATA_VERSION = "alpaca-iex-v2-25-2021-05-21-to-2026-07-20-contiguous"
INITIAL_CAPITAL = Decimal("100000")
END = date(2026, 7, 20)

# Reporting windows ending at catalog last session.
HORIZONS: dict[str, date] = {
    "one_month": date(2026, 6, 20),
    "six_months": date(2026, 1, 20),
    "three_years": date(2023, 7, 20),
    "six_years": date(2021, 5, 21),  # full available contiguous sample (~5.16y labeled six_years by request)
}


class MonthlyBenchmark:
    def __init__(self, symbol: str, weight: Decimal, cadence: str = "weekly") -> None:
        if cadence not in {"weekly", "monthly"}:
            raise ValueError("cadence must be weekly or monthly")
        self.symbol = symbol
        self.weight = weight
        self.cadence = cadence
        self.fingerprint = f"{cadence}-{symbol.lower()}-{weight}-v1"

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        if self.cadence == "monthly":
            same = (context.execution_session.year, context.execution_session.month) == (
                context.decision_session.year,
                context.decision_session.month,
            )
        else:
            cur = context.execution_session.isocalendar()
            prev = context.decision_session.isocalendar()
            same = (cur.year, cur.week) == (prev.year, prev.week)
        if same:
            return StrategyDecision.hold(
                reason_codes=("scheduled_hold", f"{self.cadence}_cadence"),
                strategy_fingerprint=self.fingerprint,
            )
        return StrategyDecision.rebalance(
            {self.symbol: self.weight},
            reason_codes=(f"{self.cadence}_rebalance", f"matched_{self.symbol.lower()}"),
            strategy_fingerprint=self.fingerprint,
        )


def _metrics(curve: pd.DataFrame, start: date, end: date = END) -> dict[str, Any]:
    full = curve.sort_index()
    mask = pd.Series(
        [(ts.date() >= start) and (ts.date() <= end) for ts in full.index],
        index=full.index,
    )
    work = full.loc[mask]
    if work.empty:
        raise ValueError(f"no sessions between {start} and {end}")
    pos = int(full.index.get_loc(work.index[0]))
    base = float(full.iloc[pos - 1]["portfolio_value"]) if pos > 0 else float(work.iloc[0]["portfolio_value"])
    vals = work["portfolio_value"].astype(float)
    path = pd.concat([pd.Series([base]), vals.reset_index(drop=True)], ignore_index=True)
    rets = path.pct_change().dropna()
    total = float(vals.iloc[-1] / base - 1)
    sessions = int(len(work))
    ann = float((1 + total) ** (252 / sessions) - 1) if total > -1 else -1.0
    vol = float(rets.std(ddof=1) * np.sqrt(252)) if len(rets) > 1 else 0.0
    sharpe = (
        float(rets.mean() / rets.std(ddof=1) * np.sqrt(252))
        if len(rets) > 1 and rets.std(ddof=1) > 0
        else 0.0
    )
    max_dd = float((path / path.cummax() - 1).min())
    return {
        "start_boundary": start.isoformat(),
        "start_session": work.index.min().date().isoformat(),
        "end_session": work.index.max().date().isoformat(),
        "base_session": (
            full.index[pos - 1].date().isoformat() if pos > 0 else work.index[0].date().isoformat()
        ),
        "sessions": sessions,
        "total_return": total,
        "annualized_return": ann,
        "annualized_volatility": vol,
        "annualized_sharpe": sharpe,
        "maximum_drawdown": max_dd,
        "average_gross_exposure": float(work["gross_exposure"].mean()),
        "total_turnover": float(work["turnover"].sum()),
        "modeled_transaction_costs": float(work["transaction_costs"].sum()),
        "ending_portfolio_value": float(vals.iloc[-1]),
        "starting_portfolio_value": base,
    }


def _run(bars: pd.DataFrame, strategy: Any, settings: Settings) -> pd.DataFrame:
    backtester = DailyEventBacktester(
        initial_capital=INITIAL_CAPITAL,
        slippage_bps=settings.slippage_bps,
        commission_per_share=settings.commission_per_share,
        commission_minimum=settings.commission_minimum,
    )
    fingerprint = (
        strategy_fingerprint(strategy.spec, strategy.universe)
        if isinstance(strategy, DiversifiedRiskStrategy)
        else strategy.fingerprint
    )
    result = backtester.run(
        bars,
        strategy,
        expected_symbols=universe_symbols(),
        expected_strategy_fingerprint=fingerprint,
    )
    curve = result.equity_curve.copy()
    curve.index = pd.to_datetime(curve.index, utc=True)
    return curve


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--data-version", default=DEFAULT_DATA_VERSION)
    parser.add_argument(
        "--output",
        default="data/strategy-full-activation-research.json",
    )
    args = parser.parse_args()

    settings = Settings.from_env()
    entry, bars, _ = LocalDataCatalog(settings.data_path).read_verified_version(
        dataset=args.dataset,
        data_version=args.data_version,
    )
    bars = require_all_sessions_complete(bars, expected_symbols=universe_symbols())

    fa_spec = full_activation_spec()
    v21_spec = DiversifiedRiskSpec()
    strategies: dict[str, Any] = {
        "full_activation": DiversifiedRiskStrategy(fa_spec),
        "v2_1_monthly_defensive": DiversifiedRiskStrategy(v21_spec),
        "full_activation_no_risk_state": DiversifiedRiskStrategy(
            replace(fa_spec, strategy_id="diversified-risk-full-activation-no-risk", use_risk_state=False)
        ),
        "spy_60_weekly": MonthlyBenchmark("SPY", Decimal("0.60"), cadence="weekly"),
        "spy_98_weekly": MonthlyBenchmark("SPY", Decimal("0.98"), cadence="weekly"),
        "qqq_98_weekly": MonthlyBenchmark("QQQ", Decimal("0.98"), cadence="weekly"),
    }

    curves = {name: _run(bars, strategy, settings) for name, strategy in strategies.items()}
    report: dict[str, Any] = {
        "profile": {
            "strategy_id": fa_spec.strategy_id,
            "rebalance_cadence": fa_spec.rebalance_cadence,
            "max_gross_exposure": str(fa_spec.max_gross_exposure),
            "max_single_name_weight": str(fa_spec.max_single_name_weight),
            "risk_off_scale": str(fa_spec.risk_off_scale),
            "use_risk_state": fa_spec.use_risk_state,
            "use_inverse_volatility": fa_spec.use_inverse_volatility,
            "use_trend": fa_spec.use_trend,
            "sleeve_budgets": {name: str(budget) for name, budget in fa_spec.sleeve_budgets},
            "fingerprint": strategy_fingerprint(fa_spec),
        },
        "baseline_v21": {
            "strategy_id": v21_spec.strategy_id,
            "rebalance_cadence": v21_spec.rebalance_cadence,
            "max_gross_exposure": str(v21_spec.max_gross_exposure),
            "risk_off_scale": str(v21_spec.risk_off_scale),
            "fingerprint": strategy_fingerprint(v21_spec),
        },
        "catalog": {
            "dataset": entry.dataset,
            "data_version": entry.data_version,
            "canonical_sha256": entry.canonical_sha256,
            "parquet_sha256": entry.parquet_sha256,
            "first_session": entry.first_session.isoformat(),
            "last_session": entry.last_session.isoformat(),
            "rows": entry.row_count,
        },
        "cost_model": {
            "initial_capital": str(INITIAL_CAPITAL),
            "slippage_bps": str(settings.slippage_bps),
            "commission_per_share": str(settings.commission_per_share),
            "commission_minimum": str(settings.commission_minimum),
            "cash_return": "0",
        },
        "horizons": {},
        "paths": {},
    }

    for name, curve in curves.items():
        path_horizons = {}
        for horizon, start in HORIZONS.items():
            path_horizons[horizon] = _metrics(curve, start, END)
        report["paths"][name] = {
            "horizons": path_horizons,
            "terminal_value": float(curve["portfolio_value"].iloc[-1]),
        }

    # Compact comparison table for full_activation vs peers per horizon.
    for horizon in HORIZONS:
        report["horizons"][horizon] = {
            name: report["paths"][name]["horizons"][horizon]
            for name in report["paths"]
        }

    fa = report["paths"]["full_activation"]["horizons"]
    v21 = report["paths"]["v2_1_monthly_defensive"]["horizons"]
    spy98 = report["paths"]["spy_98_weekly"]["horizons"]
    report["decision"] = {
        "more_offensive_than_v21": True,
        "beats_v21_return": {
            horizon: fa[horizon]["total_return"] > v21[horizon]["total_return"] for horizon in HORIZONS
        },
        "beats_spy98_return": {
            horizon: fa[horizon]["total_return"] > spy98[horizon]["total_return"] for horizon in HORIZONS
        },
        "shallower_dd_than_spy98": {
            horizon: abs(fa[horizon]["maximum_drawdown"]) < abs(spy98[horizon]["maximum_drawdown"])
            for horizon in HORIZONS
        },
        "note": (
            "six_years label uses the longest contiguous complete sample from 2021-05-21 "
            "(~5.16 years), not a true calendar six-year path."
        ),
    }

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(output), "decision": report["decision"]}, indent=2))
    for horizon in HORIZONS:
        row = report["horizons"][horizon]
        print(
            horizon,
            "FA",
            round(row["full_activation"]["total_return"] * 100, 2),
            "V21",
            round(row["v2_1_monthly_defensive"]["total_return"] * 100, 2),
            "SPY98",
            round(row["spy_98_weekly"]["total_return"] * 100, 2),
            "FA_dd",
            round(row["full_activation"]["maximum_drawdown"] * 100, 2),
            "gross",
            round(row["full_activation"]["average_gross_exposure"] * 100, 1),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
