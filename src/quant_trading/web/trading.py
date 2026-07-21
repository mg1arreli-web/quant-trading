"""Trading summary projections from cached V2.1 research replays (not live trading)."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd

from ..config import Settings
from ..data.catalog import LocalDataCatalog
from ..research.backtest import DailyEventBacktester, StrategyContext, StrategyDecision
from ..strategy.v2 import (
    DiversifiedRiskSpec,
    DiversifiedRiskStrategy,
    strategy_fingerprint,
    universe_symbols,
)
from .evidence import DEFAULT_V21_ARTIFACT, load_strategy_v21_artifact

DEFAULT_DATASET = "alpaca_daily_iex_all_eod"
DEFAULT_DATA_VERSION = "alpaca-iex-v2-25-2022-01-03-to-2026-07-20"
INITIAL_CAPITAL = Decimal("100000")


class TradingSummaryError(RuntimeError):
    """Raised when a trading summary projection cannot be built."""


class _MonthlySpyBenchmark:
    fingerprint = "monthly-spy-60-v1"

    def __call__(self, context: StrategyContext) -> StrategyDecision:
        same_month = (context.execution_session.year, context.execution_session.month) == (
            context.decision_session.year,
            context.decision_session.month,
        )
        if same_month:
            return StrategyDecision.hold(
                reason_codes=("scheduled_hold", "monthly_cadence"),
                strategy_fingerprint=self.fingerprint,
            )
        return StrategyDecision.rebalance(
            {"SPY": Decimal("0.60")},
            reason_codes=("monthly_rebalance", "matched_spy"),
            strategy_fingerprint=self.fingerprint,
        )


def _parse_date(value: str | None) -> date | None:
    if value is None or value == "":
        return None
    return date.fromisoformat(value)


def _metrics_from_curve(curve: pd.DataFrame, *, start: date | None, end: date | None) -> dict[str, Any]:
    if curve.empty:
        raise TradingSummaryError("equity curve is empty")
    full = curve.copy()
    full.index = pd.to_datetime(full.index, utc=True)
    full = full.sort_index()
    mask = pd.Series(True, index=full.index)
    if start is not None:
        mask &= pd.Series([ts.date() >= start for ts in full.index], index=full.index)
    if end is not None:
        mask &= pd.Series([ts.date() <= end for ts in full.index], index=full.index)
    work = full.loc[mask]
    if work.empty:
        raise TradingSummaryError("no sessions in the selected range")

    first_pos = full.index.get_loc(work.index[0])
    if isinstance(first_pos, slice):
        first_pos = first_pos.start or 0
    if isinstance(first_pos, (list, tuple)):
        first_pos = int(first_pos[0])
    first_pos = int(first_pos)
    if first_pos > 0:
        base_value = float(full.iloc[first_pos - 1]["portfolio_value"])
        base_session = full.index[first_pos - 1].date().isoformat()
    else:
        base_value = float(work.iloc[0]["portfolio_value"])
        base_session = work.index[0].date().isoformat()

    values = work["portfolio_value"].astype(float)
    path = pd.concat([pd.Series([base_value]), values.reset_index(drop=True)], ignore_index=True)
    returns = path.pct_change().dropna()
    total_return = float(values.iloc[-1] / base_value - 1) if base_value else 0.0
    sessions = int(len(work))
    annualized_return = (
        float((1 + total_return) ** (252 / sessions) - 1) if sessions > 0 and total_return > -1 else -1.0
    )
    vol = float(returns.std(ddof=1) * math.sqrt(252)) if len(returns) > 1 else 0.0
    sharpe = (
        float(returns.mean() / returns.std(ddof=1) * math.sqrt(252))
        if len(returns) > 1 and returns.std(ddof=1) > 0
        else 0.0
    )
    drawdown = path / path.cummax() - 1
    max_dd = float(drawdown.min())
    downside = returns[returns < 0]
    downside_std = float(downside.std(ddof=1)) if len(downside) > 1 else 0.0
    sortino = float(returns.mean() / downside_std * math.sqrt(252)) if downside_std > 0 else 0.0
    calmar = float(annualized_return / abs(max_dd)) if max_dd < 0 else 0.0
    turnover = float(work["turnover"].sum()) if "turnover" in work else 0.0
    costs = float(work["transaction_costs"].sum()) if "transaction_costs" in work else 0.0
    gross = float(work["gross_exposure"].mean()) if "gross_exposure" in work else 0.0

    return {
        "start_session": work.index.min().date().isoformat(),
        "end_session": work.index.max().date().isoformat(),
        "base_session": base_session,
        "sessions": sessions,
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": vol,
        "annualized_sharpe": sharpe,
        "sortino": sortino,
        "calmar": calmar,
        "maximum_drawdown": max_dd,
        "total_turnover": turnover,
        "modeled_transaction_costs": costs,
        "average_gross_exposure": gross,
        "ending_portfolio_value": float(values.iloc[-1]),
        "starting_portfolio_value": base_value,
        "daily_win_rate": float((returns > 0).mean()) if len(returns) else 0.0,
        "best_day_return": float(returns.max()) if len(returns) else 0.0,
        "worst_day_return": float(returns.min()) if len(returns) else 0.0,
    }


def _series_points(curve: pd.DataFrame, *, start: date | None, end: date | None) -> list[dict[str, Any]]:
    work = curve.copy()
    work.index = pd.to_datetime(work.index, utc=True)
    work = work.sort_index()
    mask = pd.Series(True, index=work.index)
    if start is not None:
        mask &= pd.Series([ts.date() >= start for ts in work.index], index=work.index)
    if end is not None:
        mask &= pd.Series([ts.date() <= end for ts in work.index], index=work.index)
    work = work.loc[mask]
    points: list[dict[str, Any]] = []
    peak = None
    for raw_ts, row in work.iterrows():
        value = float(row["portfolio_value"])
        peak = value if peak is None else max(peak, value)
        dd = value / peak - 1 if peak else 0.0
        ts = pd.Timestamp(str(raw_ts))
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        else:
            ts = ts.tz_convert("UTC")
        points.append(
            {
                "session": ts.date().isoformat(),
                "portfolio_value": value,
                "gross_exposure": float(row.get("gross_exposure", 0.0)),
                "turnover": float(row.get("turnover", 0.0)),
                "transaction_costs": float(row.get("transaction_costs", 0.0)),
                "drawdown": dd,
            }
        )
    return points


class TradingSummaryService:
    """Build and cache research-replay trading summaries for the dashboard."""

    def __init__(
        self,
        settings: Settings,
        *,
        research_artifact: Path | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self.settings = settings
        self.research_artifact = research_artifact or DEFAULT_V21_ARTIFACT
        self.cache_dir = (cache_dir or settings.data_path / ".trading-summary-cache").expanduser()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._memory: dict[str, dict[str, Any]] = {}

    def _cache_key(self) -> str:
        parts = [
            DEFAULT_DATASET,
            DEFAULT_DATA_VERSION,
            str(self.settings.slippage_bps),
            str(self.settings.commission_per_share),
            str(self.settings.commission_minimum),
            DiversifiedRiskSpec().strategy_id,
            DiversifiedRiskSpec().rebalance_cadence,
        ]
        if self.research_artifact.exists():
            parts.append(hashlib.sha256(self.research_artifact.read_bytes()).hexdigest())
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]

    def _run_paths(self) -> dict[str, Any]:
        catalog = LocalDataCatalog(self.settings.data_path)
        try:
            entry, bars, _ = catalog.read_verified_version(
                dataset=DEFAULT_DATASET,
                data_version=DEFAULT_DATA_VERSION,
            )
        except Exception as error:  # pragma: no cover - data environment dependent
            raise TradingSummaryError(f"verified catalog unavailable: {error}") from error

        if tuple(entry.expected_symbols) != universe_symbols():
            raise TradingSummaryError("catalog universe does not match frozen V2 registry")

        settings = self.settings
        backtester = DailyEventBacktester(
            initial_capital=INITIAL_CAPITAL,
            slippage_bps=settings.slippage_bps,
            commission_per_share=settings.commission_per_share,
            commission_minimum=settings.commission_minimum,
        )
        candidate: DiversifiedRiskStrategy | _MonthlySpyBenchmark = DiversifiedRiskStrategy()
        passive: DiversifiedRiskStrategy | _MonthlySpyBenchmark = DiversifiedRiskStrategy(
            replace(
                DiversifiedRiskSpec(),
                strategy_id="diversified-passive-monthly",
                use_trend=False,
                use_inverse_volatility=False,
                use_risk_state=False,
            )
        )
        spy: DiversifiedRiskStrategy | _MonthlySpyBenchmark = _MonthlySpyBenchmark()
        paths: dict[str, Any] = {}
        strategy_map: dict[str, DiversifiedRiskStrategy | _MonthlySpyBenchmark] = {
            "diversified_risk_v2_1": candidate,
            "diversified_passive_monthly": passive,
            "spy_60_monthly": spy,
        }
        for name, strategy in strategy_map.items():
            if isinstance(strategy, DiversifiedRiskStrategy):
                fingerprint = strategy_fingerprint(strategy.spec, strategy.universe)
            else:
                fingerprint = strategy.fingerprint
            result = backtester.run(
                bars,
                strategy,
                expected_symbols=universe_symbols(),
                expected_strategy_fingerprint=fingerprint,
            )
            curve = result.equity_curve.copy()
            curve.index = pd.to_datetime(curve.index, utc=True)
            # serialize decisions summary
            decisions: list[dict[str, Any]] = []
            for execution, decision in sorted(result.decisions_by_execution_session.items(), key=lambda item: item[0]):
                decisions.append(
                    {
                        "execution_session": pd.Timestamp(execution).tz_localize("UTC").date().isoformat()
                    if pd.Timestamp(execution).tzinfo is None
                    else pd.Timestamp(execution).tz_convert("UTC").date().isoformat(),
                        "action": decision.action,
                        "reason_codes": list(decision.reason_codes),
                        "target_weights": {k: str(v) for k, v in decision.weight_map().items()},
                        "target_gross": str(sum(decision.weight_map().values(), Decimal("0"))),
                    }
                )
            last_execution = max(result.decisions_by_execution_session)
            last_decision = result.decisions_by_execution_session[last_execution]
            last_weights = {
                symbol: str(weight)
                for symbol, weight in last_decision.weight_map().items()
            }
            holdings = last_weights
            if not holdings:
                for execution in sorted(result.weights_by_execution_session, reverse=True):
                    weights = result.weights_by_execution_session[execution]
                    if weights:
                        holdings = {symbol: str(weight) for symbol, weight in weights.items()}
                        break
            last_session = pd.Timestamp(last_execution)
            if last_session.tzinfo is None:
                last_session = last_session.tz_localize("UTC")
            else:
                last_session = last_session.tz_convert("UTC")
            paths[name] = {
                "fingerprint": fingerprint,
                "curve": [
                    {
                        "session": (
                            pd.Timestamp(str(ts)).tz_convert("UTC").date().isoformat()
                            if pd.Timestamp(str(ts)).tzinfo
                            else pd.Timestamp(str(ts), tz="UTC").date().isoformat()
                        ),
                        "portfolio_value": float(row["portfolio_value"]),
                        "gross_exposure": float(row["gross_exposure"]),
                        "turnover": float(row["turnover"]),
                        "transaction_costs": float(row["transaction_costs"]),
                    }
                    for ts, row in curve.iterrows()
                ],
                "decisions": decisions,
                "last_decision": {
                    "execution_session": last_session.date().isoformat(),
                    "action": last_decision.action,
                    "reason_codes": list(last_decision.reason_codes),
                    "target_weights": last_weights,
                    "holdings": holdings,
                },
            }
        payload = {
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "dataset": entry.dataset,
            "data_version": entry.data_version,
            "catalog_canonical_sha256": entry.canonical_sha256,
            "initial_capital": str(INITIAL_CAPITAL),
            "paths": paths,
        }
        return payload

    def load_or_build(self, *, refresh: bool = False) -> dict[str, Any]:
        key = self._cache_key()
        if not refresh and key in self._memory:
            return self._memory[key]
        cache_path = self.cache_dir / f"trading-summary-{key}.json"
        if not refresh and cache_path.exists():
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            assert isinstance(payload, dict)
            self._memory[key] = payload
            return payload
        payload = self._run_paths()
        cache_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        self._memory[key] = payload
        return payload

    def summary(
        self,
        *,
        path_name: str = "diversified_risk_v2_1",
        start: str | None = None,
        end: str | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        start_date = _parse_date(start)
        end_date = _parse_date(end)
        try:
            research = load_strategy_v21_artifact(self.research_artifact)
            research_state = "ready"
            research_error = None
        except FileNotFoundError as error:
            research = None
            research_state = "missing"
            research_error = str(error)

        try:
            bundle = self.load_or_build(refresh=refresh)
            replay_state = "ready"
            replay_error = None
        except TradingSummaryError as error:
            bundle = None
            replay_state = "unavailable"
            replay_error = str(error)

        status = {
            "mode": "research_replay",
            "live_trading_enabled": False,
            "order_submission_enabled": self.settings.order_submission_enabled,
            "dry_run": self.settings.dry_run,
            "environment": self.settings.environment,
            "strategy_id": DiversifiedRiskSpec().strategy_id,
            "rebalance_cadence": DiversifiedRiskSpec().rebalance_cadence,
            "research_state": research_state,
            "research_error": research_error,
            "replay_state": replay_state,
            "replay_error": replay_error,
            "note": (
                "No live trading loop is running. Charts and holdings are reconstructed from the "
                "frozen V2.1 research replay until paper/live authorization exists."
            ),
        }

        if bundle is None:
            return {
                "status": status,
                "selected_path": path_name,
                "range": {"start": start, "end": end},
                "metrics": None,
                "series": [],
                "comparators": {},
                "research_reference": None
                if research is None
                else {
                    "artifact_sha256": research["artifact_sha256"],
                    "promotion_assessment": research["promotion_assessment"],
                    "candidate_three_year": research["candidate_three_year"],
                    "decision_diagnostics": research["strategies"]
                    .get("diversified_risk_v2_1", {})
                    .get("decision_diagnostics"),
                },
            }

        if path_name not in bundle["paths"]:
            raise TradingSummaryError(f"unknown path: {path_name}")

        def curve_from_points(points: list[dict[str, Any]]) -> pd.DataFrame:
            frame = pd.DataFrame(points)
            frame["session"] = pd.to_datetime(frame["session"], utc=True)
            return frame.set_index("session").sort_index()

        selected = bundle["paths"][path_name]
        selected_curve = curve_from_points(selected["curve"])
        metrics = _metrics_from_curve(selected_curve, start=start_date, end=end_date)
        series = _series_points(selected_curve, start=start_date, end=end_date)

        comparators: dict[str, Any] = {}
        for name, path in bundle["paths"].items():
            if name == path_name:
                continue
            curve = curve_from_points(path["curve"])
            try:
                comparators[name] = {
                    "metrics": _metrics_from_curve(curve, start=start_date, end=end_date),
                    "series": _series_points(curve, start=start_date, end=end_date),
                    "last_decision": path["last_decision"],
                }
            except TradingSummaryError:
                continue

        # Filter decisions in range
        decisions = [
            item
            for item in selected["decisions"]
            if (start_date is None or date.fromisoformat(item["execution_session"]) >= start_date)
            and (end_date is None or date.fromisoformat(item["execution_session"]) <= end_date)
        ]
        rebalances = [item for item in decisions if item["action"] == "rebalance"]
        risk_off = sum(1 for item in rebalances if "risk_off" in item["reason_codes"])

        # latest holdings
        last = selected["last_decision"]
        holdings = [
            {"symbol": symbol, "weight": float(weight)}
            for symbol, weight in sorted(
                ((s, float(w)) for s, w in last.get("holdings", {}).items()),
                key=lambda item: item[1],
                reverse=True,
            )
        ]

        return {
            "status": {
                **status,
                "last_execution_session": last.get("execution_session"),
                "last_action": last.get("action"),
                "last_reason_codes": last.get("reason_codes"),
                "open_position_count": len(holdings),
                "current_target_gross": float(sum(item["weight"] for item in holdings)),
            },
            "selected_path": path_name,
            "available_paths": sorted(bundle["paths"]),
            "range": {
                "start": start or metrics["start_session"],
                "end": end or metrics["end_session"],
                "applied_start": metrics["start_session"],
                "applied_end": metrics["end_session"],
            },
            "metrics": metrics,
            "series": series,
            "comparators": {
                name: {
                    "metrics": payload["metrics"],
                    "series": payload["series"],
                }
                for name, payload in comparators.items()
            },
            "holdings": holdings,
            "decisions_in_range": {
                "total": len(decisions),
                "rebalances": len(rebalances),
                "holds": sum(1 for item in decisions if item["action"] == "hold"),
                "risk_off_rebalances": risk_off,
                "recent": list(reversed(rebalances[-20:])),
            },
            "provenance": {
                "generated_at": bundle["generated_at"],
                "dataset": bundle["dataset"],
                "data_version": bundle["data_version"],
                "catalog_canonical_sha256": bundle["catalog_canonical_sha256"],
                "initial_capital": bundle["initial_capital"],
                "cache_key": self._cache_key(),
            },
            "research_reference": None
            if research is None
            else {
                "artifact_sha256": research["artifact_sha256"],
                "promotion_assessment": research["promotion_assessment"],
                "candidate_three_year": research["candidate_three_year"],
                "historical_uncertainty": research.get("historical_uncertainty"),
                "decision_diagnostics": research["strategies"]
                .get("diversified_risk_v2_1", {})
                .get("decision_diagnostics"),
            },
        }
