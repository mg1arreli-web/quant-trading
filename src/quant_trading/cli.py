"""Explicit local CLI for V1.1 backtests and dry-run planning."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import cast

import pandas as pd

from .config import Settings
from .data.alpaca_bars import AlpacaDailyBarsReader
from .data.catalog import LocalDataCatalog
from .errors import InsufficientHistoryError
from .ledger import Ledger
from .research.backtest import DailyEventBacktester, WeightFunction
from .services import build_plan, default_decision_timestamp, persist_dry_run
from .strategy.benchmarks import equal_weight, momentum_shadow_weights


def _read_bars(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def _attainable_gross(symbols: list[str], settings: Settings) -> Decimal:
    return min(settings.max_gross_exposure, settings.max_single_name_weight * Decimal(len(symbols)))


def _strategy(name: str, settings: Settings) -> WeightFunction:
    if name == "equal-weight":
        return lambda history: equal_weight(
            sorted(history["symbol"].unique()), _attainable_gross(sorted(history["symbol"].unique()), settings)
        )
    return lambda history: momentum_shadow_weights(
        history,
        lookback=20,
        gross_exposure=settings.max_gross_exposure,
        max_single_name_weight=settings.max_single_name_weight,
    )


def backtest_command(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    bars = _read_bars(args.bars)
    result = DailyEventBacktester(
        slippage_bps=settings.slippage_bps,
        commission_per_share=settings.commission_per_share,
        commission_minimum=settings.commission_minimum,
    ).run(bars, _strategy(args.strategy, settings))
    print(result.equity_curve.to_csv())
    return 0


def dry_run_command(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    bars = _read_bars(args.bars)
    market_date = date.fromisoformat(args.market_date)
    attainable_gross = _attainable_gross(args.symbols, settings)
    target_weights = equal_weight(args.symbols, attainable_gross)
    decision_ts = default_decision_timestamp(market_date)
    plan = build_plan(
        strategy_id=args.strategy,
        strategy_version="v1.1",
        market_date=market_date,
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="local-csv-v1",
        bars=bars,
        target_weights=target_weights,
        settings=settings,
    )
    prices = {symbol: Decimal(str(price)) for symbol, price in zip(args.symbols, args.prices, strict=True)}
    ledger = Ledger(settings.db_path)
    client_ids = persist_dry_run(
        plan,
        prices,
        settings,
        ledger,
        account_equity=args.account_equity,
        current_quantities={},
    )
    print({"plan_id": str(plan.plan_id), "status": plan.status, "client_order_ids": client_ids})
    return 0


def plan_command(args: argparse.Namespace) -> int:
    """Create an immutable, non-executable plan from versioned local catalog data."""
    settings = Settings.from_env()
    catalog = LocalDataCatalog(settings.data_path)
    bars = catalog.read_bars(dataset=args.dataset, data_version=args.data_version)
    market_date = date.fromisoformat(args.market_date)
    latest_session = bars["session"].max()
    symbols = sorted(bars.loc[bars["session"] == latest_session, "symbol"].unique())
    gross = _attainable_gross(symbols, settings)
    if args.strategy == "equal-weight":
        weights = equal_weight(symbols, gross)
    else:
        try:
            weights = momentum_shadow_weights(
                bars,
                lookback=args.lookback,
                gross_exposure=gross,
                max_single_name_weight=settings.max_single_name_weight,
            )
        except InsufficientHistoryError:
            weights = {}
    decision_ts = default_decision_timestamp(market_date)
    plan = build_plan(
        strategy_id=args.strategy,
        strategy_version="v1.1",
        market_date=market_date,
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version=args.data_version,
        bars=bars,
        target_weights=weights,
        settings=settings,
    )
    Ledger(settings.db_path).record_plan(plan)
    print(plan.model_dump(mode="json"))
    return 0


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def ingest_command(args: argparse.Namespace) -> int:
    """Read daily market data only; no trading client is constructed."""
    settings = Settings.from_env()
    start = _parse_utc(args.start)
    end = _parse_utc(args.end)
    reader = AlpacaDailyBarsReader.from_env()
    entry = reader.ingest(
        LocalDataCatalog(settings.data_path),
        symbols=args.symbols,
        start=start,
        end=end,
        data_version=args.data_version,
    )
    print(entry.model_dump(mode="json"))
    return 0


def ledger_command(_: argparse.Namespace) -> int:
    settings = Settings.from_env()
    print(Ledger(settings.db_path).plans())
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="quant", description="V1.1 paper-only research and dry-run CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backtest = subparsers.add_parser("backtest")
    backtest.add_argument("--bars", type=Path, required=True)
    backtest.add_argument("--strategy", choices=("equal-weight", "momentum"), default="equal-weight")
    backtest.set_defaults(func=backtest_command)

    dry_run = subparsers.add_parser("dry-run")
    dry_run.add_argument("--bars", type=Path, required=True)
    dry_run.add_argument("--market-date", required=True)
    dry_run.add_argument("--strategy", default="equal_weight_benchmark")
    dry_run.add_argument("--symbols", nargs="+", required=True)
    dry_run.add_argument("--prices", nargs="+", required=True, type=Decimal)
    dry_run.add_argument("--account-equity", required=True, type=Decimal)
    dry_run.set_defaults(func=dry_run_command)

    plan = subparsers.add_parser("plan")
    plan.add_argument("--dataset", required=True)
    plan.add_argument("--data-version", required=True)
    plan.add_argument("--market-date", required=True)
    plan.add_argument("--strategy", choices=("equal-weight", "momentum"), default="equal-weight")
    plan.add_argument("--lookback", type=int, default=20)
    plan.set_defaults(func=plan_command)

    ingest = subparsers.add_parser("ingest")
    ingest.add_argument("--symbols", nargs="+", required=True)
    ingest.add_argument("--start", required=True, help="ISO date or datetime, interpreted as UTC")
    ingest.add_argument("--end", required=True, help="ISO date or datetime, interpreted as UTC")
    ingest.add_argument("--data-version", required=True)
    ingest.set_defaults(func=ingest_command)

    ledger = subparsers.add_parser("ledger")
    ledger.set_defaults(func=ledger_command)
    args = parser.parse_args()
    handler = cast(Callable[[argparse.Namespace], int], args.func)
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
