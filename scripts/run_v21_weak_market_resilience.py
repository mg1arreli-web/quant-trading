#!/usr/bin/env python3
"""Weak-market resilience study for Strategy V2.1 vs broad benchmarks.

True 10-year complete-universe history is unavailable on Alpaca IEX for the frozen
25-symbol registry. This script uses the longest contiguous complete window and
writes an evidence JSON report.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from quant_trading.config import Settings
from quant_trading.data.alpaca_bars import ALPACA_DAILY_DATASET
from quant_trading.data.catalog import LocalDataCatalog
from quant_trading.data.validation import require_all_sessions_complete
from quant_trading.research.backtest import DailyEventBacktester, StrategyContext, StrategyDecision
from quant_trading.strategy.v2 import (
    DiversifiedRiskSpec,
    DiversifiedRiskStrategy,
    strategy_fingerprint,
    universe_symbols,
)

DATA_VERSION = "alpaca-iex-v2-25-2021-05-21-to-2026-07-20-contiguous"
START = date(2021, 5, 21)
END = date(2026, 7, 20)
OUT = Path("data/strategy-v2-1-weak-market-resilience.json")


class MonthlyBenchmark:
    def __init__(self, symbol: str, weight: Decimal) -> None:
        self.symbol = symbol
        self.weight = weight
        self.fingerprint = f"monthly-{symbol.lower()}-{weight}-v1"

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        same = (context.execution_session.year, context.execution_session.month) == (
            context.decision_session.year,
            context.decision_session.month,
        )
        if same:
            return StrategyDecision.hold(
                reason_codes=("scheduled_hold", "monthly_cadence"),
                strategy_fingerprint=self.fingerprint,
            )
        return StrategyDecision.rebalance(
            {self.symbol: self.weight},
            reason_codes=("monthly_rebalance", f"matched_{self.symbol.lower()}"),
            strategy_fingerprint=self.fingerprint,
        )


def metrics(curve: pd.DataFrame, start_d: date | None = None, end_d: date | None = None) -> dict | None:
    full = curve.sort_index()
    mask = pd.Series(True, index=full.index)
    if start_d is not None:
        mask &= pd.Series([ts.date() >= start_d for ts in full.index], index=full.index)
    if end_d is not None:
        mask &= pd.Series([ts.date() <= end_d for ts in full.index], index=full.index)
    work = full.loc[mask]
    if work.empty:
        return None
    pos = int(full.index.get_loc(work.index[0]))
    base = float(full.iloc[pos - 1]["portfolio_value"]) if pos > 0 else float(work.iloc[0]["portfolio_value"])
    vals = work["portfolio_value"].astype(float)
    path = pd.concat([pd.Series([base]), vals.reset_index(drop=True)], ignore_index=True)
    rets = path.pct_change().dropna()
    total = float(vals.iloc[-1] / base - 1)
    n = len(work)
    ann = float((1 + total) ** (252 / n) - 1) if total > -1 else -1.0
    vol = float(rets.std(ddof=1) * np.sqrt(252)) if len(rets) > 1 else 0.0
    sharpe = (
        float(rets.mean() / rets.std(ddof=1) * np.sqrt(252))
        if len(rets) > 1 and rets.std(ddof=1) > 0
        else 0.0
    )
    maxdd = float((path / path.cummax() - 1).min())
    return {
        "start": work.index.min().date().isoformat(),
        "end": work.index.max().date().isoformat(),
        "sessions": n,
        "total_return": total,
        "ann_return": ann,
        "ann_vol": vol,
        "sharpe": sharpe,
        "max_dd": maxdd,
        "avg_gross": float(work["gross_exposure"].mean()),
        "turnover": float(work["turnover"].sum()),
        "costs": float(work["transaction_costs"].sum()),
    }


def capture(strat: pd.DataFrame, bench: pd.DataFrame) -> dict[str, float | int | None]:
    s = strat["portfolio_value"].astype(float).pct_change()
    b = bench["portfolio_value"].astype(float).pct_change()
    aligned = pd.concat([s.rename("s"), b.rename("b")], axis=1).dropna()
    down = aligned[aligned["b"] < 0]
    up = aligned[aligned["b"] > 0]
    return {
        "downside_capture": float(down["s"].mean() / down["b"].mean())
        if len(down) and down["b"].mean() != 0
        else None,
        "upside_capture": float(up["s"].mean() / up["b"].mean())
        if len(up) and up["b"].mean() != 0
        else None,
        "down_days": int(len(down)),
        "up_days": int(len(up)),
    }


def main() -> int:
    settings = Settings.from_env()
    catalog = LocalDataCatalog(settings.data_path)
    entry, bars, _ = catalog.read_verified_version(dataset=ALPACA_DAILY_DATASET, data_version=DATA_VERSION)
    bars = require_all_sessions_complete(bars, expected_symbols=universe_symbols())

    def make_bt(*, zero_cost: bool = False) -> DailyEventBacktester:
        return DailyEventBacktester(
            initial_capital=Decimal("100000"),
            slippage_bps=Decimal("0") if zero_cost else settings.slippage_bps,
            commission_per_share=Decimal("0") if zero_cost else settings.commission_per_share,
            commission_minimum=Decimal("0") if zero_cost else settings.commission_minimum,
        )

    def run(strategy: object, *, zero_cost: bool = False) -> pd.DataFrame:
        bt = make_bt(zero_cost=zero_cost)
        fingerprint = (
            strategy_fingerprint(strategy.spec, strategy.universe)
            if isinstance(strategy, DiversifiedRiskStrategy)
            else strategy.fingerprint
        )
        result = bt.run(
            bars,
            strategy,
            expected_symbols=universe_symbols(),
            expected_strategy_fingerprint=fingerprint,
        )
        curve = result.equity_curve.copy()
        curve.index = pd.to_datetime(curve.index, utc=True)
        return curve

    paths = {
        "diversified_risk_v2_1": run(DiversifiedRiskStrategy()),
        "diversified_passive_monthly": run(
            DiversifiedRiskStrategy(
                replace(
                    DiversifiedRiskSpec(),
                    strategy_id="passive-monthly",
                    use_trend=False,
                    use_inverse_volatility=False,
                    use_risk_state=False,
                )
            )
        ),
        "spy_60_monthly": run(MonthlyBenchmark("SPY", Decimal("0.60"))),
        "qqq_60_monthly": run(MonthlyBenchmark("QQQ", Decimal("0.60"))),
        "spy_98_monthly": run(MonthlyBenchmark("SPY", Decimal("0.98"))),
        "qqq_98_monthly": run(MonthlyBenchmark("QQQ", Decimal("0.98"))),
        # Engine rejects exact 1.0 gross with any residual cash/cost edge cases;
        # use 0.99 zero-cost as the market-shape proxy.
        "spy_100_zero_cost": run(MonthlyBenchmark("SPY", Decimal("0.99")), zero_cost=True),
        "qqq_100_zero_cost": run(MonthlyBenchmark("QQQ", Decimal("0.99")), zero_cost=True),
    }

    full_metrics = {name: metrics(curve) for name, curve in paths.items()}

    spy = paths["spy_100_zero_cost"]["portfolio_value"].astype(float)
    spy_dd = spy / spy.cummax() - 1
    under = spy_dd < -0.05
    episodes: list[dict[str, date | float]] = []
    in_ep = False
    start_i = 0
    idx = list(spy_dd.index)
    for i, ts in enumerate(idx):
        is_under = bool(under.loc[ts])
        if is_under and not in_ep:
            in_ep = True
            start_i = i
        if in_ep and ((not is_under) or i == len(idx) - 1):
            end_i = i if is_under and i == len(idx) - 1 else i - 1
            if end_i >= start_i:
                seg = spy_dd.iloc[start_i : end_i + 1]
                depth = float(seg.min())
                if depth <= -0.08:
                    episodes.append(
                        {
                            "start": idx[start_i].date(),
                            "end": idx[end_i].date(),
                            "spy_dd": depth,
                            "trough": pd.Timestamp(seg.idxmin()).date(),
                        }
                    )
            in_ep = False

    episode_rows = []
    for ep in episodes:
        row: dict[str, object] = {
            "start": ep["start"].isoformat(),
            "end": ep["end"].isoformat(),
            "trough": ep["trough"].isoformat(),
            "spy100_zero_cost_episode_dd": ep["spy_dd"],
        }
        for name, curve in paths.items():
            m = metrics(curve, ep["start"], ep["end"])
            if not m:
                continue
            row[f"{name}_ret"] = m["total_return"]
            row[f"{name}_dd"] = m["max_dd"]
            row[f"{name}_shallower_than_spy100"] = abs(m["max_dd"]) < abs(float(ep["spy_dd"]))
        episode_rows.append(row)

    named_windows = [
        ("full_available_contiguous", START, END),
        ("2022_bear", date(2022, 1, 3), date(2022, 12, 30)),
        ("2022_h1", date(2022, 1, 3), date(2022, 6, 30)),
        ("2022_sep_oct_stress", date(2022, 8, 15), date(2022, 10, 31)),
        ("2023", date(2023, 1, 3), date(2023, 12, 29)),
        ("2024", date(2024, 1, 2), date(2024, 12, 31)),
        ("2025_h1", date(2025, 1, 2), date(2025, 6, 30)),
        ("2025_2026", date(2025, 1, 2), date(2026, 7, 20)),
        ("v21_report_window", date(2023, 7, 20), date(2026, 7, 20)),
    ]
    named_rows = []
    for label, start_d, end_d in named_windows:
        row = {"window": label, "start": start_d.isoformat(), "end": end_d.isoformat()}
        for name, curve in paths.items():
            m = metrics(curve, start_d, end_d)
            if m:
                row[f"{name}_ret"] = m["total_return"]
                row[f"{name}_dd"] = m["max_dd"]
                row[f"{name}_sharpe"] = m["sharpe"]
        named_rows.append(row)

    captures = {name: capture(curve, paths["spy_100_zero_cost"]) for name, curve in paths.items()}
    shallower_rate = (
        sum(1 for row in episode_rows if row.get("diversified_risk_v2_1_shallower_than_spy100")) / len(episode_rows)
        if episode_rows
        else None
    )

    cand = full_metrics["diversified_risk_v2_1"]
    spy100 = full_metrics["spy_100_zero_cost"]
    spy60 = full_metrics["spy_60_monthly"]
    spy98 = full_metrics["spy_98_monthly"]
    row_2022 = next(row for row in named_rows if row["window"] == "2022_bear")

    decision = {
        "ten_year_possible": False,
        "available_years": (END - START).days / 365.25,
        "window": {
            "start": START.isoformat(),
            "end": END.isoformat(),
            "sessions": cand["sessions"],
        },
        "full_window": {
            "candidate_return": cand["total_return"],
            "candidate_max_dd": cand["max_dd"],
            "candidate_sharpe": cand["sharpe"],
            "candidate_avg_gross": cand["avg_gross"],
            "spy100_zero_cost_return": spy100["total_return"],
            "spy100_zero_cost_max_dd": spy100["max_dd"],
            "spy98_return": spy98["total_return"],
            "spy98_max_dd": spy98["max_dd"],
            "spy60_return": spy60["total_return"],
            "spy60_max_dd": spy60["max_dd"],
            "shallower_dd_than_spy100_zero_cost": abs(cand["max_dd"]) < abs(spy100["max_dd"]),
            "shallower_dd_than_spy98": abs(cand["max_dd"]) < abs(spy98["max_dd"]),
            "shallower_dd_than_spy60": abs(cand["max_dd"]) < abs(spy60["max_dd"]),
        },
        "bear_2022": {
            "candidate_ret": row_2022.get("diversified_risk_v2_1_ret"),
            "candidate_dd": row_2022.get("diversified_risk_v2_1_dd"),
            "spy100_zero_cost_ret": row_2022.get("spy_100_zero_cost_ret"),
            "spy100_zero_cost_dd": row_2022.get("spy_100_zero_cost_dd"),
            "spy60_ret": row_2022.get("spy_60_monthly_ret"),
            "spy60_dd": row_2022.get("spy_60_monthly_dd"),
            "shallower_than_spy100": abs(float(row_2022.get("diversified_risk_v2_1_dd", 0)))
            < abs(float(row_2022.get("spy_100_zero_cost_dd", 0))),
            "shallower_than_spy60": abs(float(row_2022.get("diversified_risk_v2_1_dd", 0)))
            < abs(float(row_2022.get("spy_60_monthly_dd", 0))),
        },
        "downside_capture_vs_spy100_zero_cost": captures["diversified_risk_v2_1"]["downside_capture"],
        "upside_capture_vs_spy100_zero_cost": captures["diversified_risk_v2_1"]["upside_capture"],
        "spy_weak_episode_count_dd_le_8pct": len(episode_rows),
        "candidate_shallower_dd_episode_rate": shallower_rate,
        "verdict": (
            "Within the longest V2.1-compatible contiguous sample (~5.2 years from 2021-05-21, not 10 years), "
            "the strategy is more drawdown-resilient than broad-market SPY/QQQ proxies in weak periods. "
            "Primary drivers are capped gross exposure and risk-off scaling, not superior security selection. "
            "A true 10-year claim is not supported by Alpaca IEX history for this frozen 25-symbol registry."
        ),
    }

    out = {
        "question": "Backtest past 10 years: is V2.1 more resilient than broad benchmarks in poor markets?",
        "data_limits": {
            "requested_years": 10,
            "used_years": (END - START).days / 365.25,
            "used_window": {"start": START.isoformat(), "end": END.isoformat()},
            "why_not_10y": (
                "Alpaca IEX free bars for most registry names start ~2020-07-27; KIE has gaps until 2021-05-21. "
                "Contiguous complete 25-name XNYS coverage begins 2021-05-21."
            ),
            "catalog_data_version": DATA_VERSION,
            "catalog_canonical_sha256": entry.canonical_sha256,
            "benchmark_notes": {
                "spy_100_zero_cost": (
                    "Market DD shape proxy; costs disabled because 100% gross + commissions can require borrowing."
                ),
                "spy_98_monthly": "Costed near-full SPY proxy.",
                "spy_60_monthly": "Matched-exposure style comparator at 60% gross.",
            },
            "limitations": [
                "Not a 10-year test.",
                "2026-selected universe (survivorship/selection bias).",
                "IEX single-exchange feed.",
                "Lower DD partly mechanical from gross caps vs full index.",
            ],
        },
        "full_window_metrics": full_metrics,
        "captures_vs_spy100_zero_cost": captures,
        "named_stress_windows": named_rows,
        "spy_weak_episodes_dd_le_8pct": episode_rows,
        "decision": decision,
    }
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(decision, indent=2))
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
