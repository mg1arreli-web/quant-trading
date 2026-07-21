"""Explicit local CLI for V1.2 research plans and dry-run evidence."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

import pandas as pd

from .config import Settings
from .data.alpaca_bars import AlpacaDailyBarsReader
from .data.catalog import LocalDataCatalog
from .data.validation import canonical_bars_sha256, normalize_expected_symbols
from .domain import DataArtifactRef, PortfolioSnapshot, RunAttempt
from .errors import DataValidationError, InsufficientHistoryError
from .identity import sha256_json
from .ledger import Ledger
from .research import backtest as backtest_module
from .research.backtest import DailyEventBacktester, StrategyContext, StrategyDecision, WeightFunction
from .services import (
    approve_dry_run,
    build_factor_snapshots,
    build_research_plan,
    default_decision_timestamp,
    persist_dry_run,
)
from .strategy.benchmarks import equal_weight, momentum_shadow_weights
from .strategy.v2 import (
    DiversifiedRiskStrategy,
    implementation_sha256,
    strategy_fingerprint,
    universe_fingerprint,
    universe_symbols,
    validate_decision_evidence,
    validate_decision_schedule,
)


def _read_bars(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def _read_portfolio_snapshot(path: Path) -> PortfolioSnapshot:
    return PortfolioSnapshot.model_validate_json(path.read_text(encoding="utf-8"))


def _json_sha256(payload: object) -> str:
    return sha256_json(payload)


def _attainable_gross(symbols: tuple[str, ...], settings: Settings) -> Decimal:
    return min(settings.max_gross_exposure, settings.max_single_name_weight * Decimal(len(symbols)))


def _strategy(name: str, settings: Settings, expected_symbols: tuple[str, ...]) -> WeightFunction:
    gross = _attainable_gross(expected_symbols, settings)
    if name == "equal-weight":
        return lambda _: StrategyDecision.rebalance(
            equal_weight(list(expected_symbols), gross),
            reason_codes=("daily_rebalance", "equal_weight_v1"),
            strategy_fingerprint="equal-weight-v1",
        )

    def momentum(context: StrategyContext) -> StrategyDecision:
        try:
            weights = momentum_shadow_weights(
                context.history,
                lookback=20,
                gross_exposure=gross,
                max_single_name_weight=settings.max_single_name_weight,
            )
        except InsufficientHistoryError:
            return StrategyDecision.hold(
                reason_codes=("warmup", "momentum_v1"),
                strategy_fingerprint="momentum-v1",
            )
        return StrategyDecision.rebalance(
            weights,
            reason_codes=("daily_rebalance", "momentum_v1"),
            strategy_fingerprint="momentum-v1",
        )

    return momentum


def _target_weights(
    name: str,
    bars: pd.DataFrame,
    expected_symbols: tuple[str, ...],
    settings: Settings,
    *,
    lookback: int,
) -> dict[str, Decimal]:
    gross = _attainable_gross(expected_symbols, settings)
    if name == "equal-weight":
        return equal_weight(list(expected_symbols), gross)
    return momentum_shadow_weights(
        bars,
        lookback=lookback,
        gross_exposure=gross,
        max_single_name_weight=settings.max_single_name_weight,
    )


def backtest_command(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    bars = _read_bars(args.bars)
    expected_symbols = normalize_expected_symbols(args.symbols)
    result = DailyEventBacktester(
        slippage_bps=settings.slippage_bps,
        commission_per_share=settings.commission_per_share,
        commission_minimum=settings.commission_minimum,
    ).run(
        bars,
        _strategy(args.strategy, settings, expected_symbols),
        expected_symbols=expected_symbols,
    )
    print(result.equity_curve.to_csv())
    return 0


def backtest_v2_command(args: argparse.Namespace) -> int:
    """Run V2 only from a verified, immutable local catalog version."""

    settings = Settings.from_env()
    entry, bars, _ = LocalDataCatalog(settings.data_path).read_verified_version(
        dataset=args.dataset,
        data_version=args.data_version,
    )
    expected_symbols = universe_symbols()
    catalog_symbols = normalize_expected_symbols(entry.expected_symbols)
    if catalog_symbols != expected_symbols:
        raise DataValidationError("V2 catalog universe does not match the frozen strategy registry")
    strategy = DiversifiedRiskStrategy()
    runner_fingerprint = strategy_fingerprint(strategy.spec, strategy.universe)
    result = DailyEventBacktester(
        slippage_bps=settings.slippage_bps,
        commission_per_share=settings.commission_per_share,
        commission_minimum=settings.commission_minimum,
    ).run(
        bars,
        strategy,
        expected_symbols=expected_symbols,
        expected_strategy_fingerprint=runner_fingerprint,
    )
    for execution_session, decision in result.decisions_by_execution_session.items():
        decision_session = cast(pd.Timestamp, result.equity_curve.at[execution_session, "decision_session"])
        validate_decision_schedule(
            decision,
            strategy.spec,
            decision_session,
            execution_session,
        )
        if decision.action == "rebalance":
            validate_decision_evidence(decision, strategy.spec, strategy.universe)
    curve = result.equity_curve
    payload = {
        "canonical_bar_sha256": entry.sha256,
        "data_version": entry.data_version,
        "dataset": entry.dataset,
        "final_portfolio_value": float(curve.iloc[-1]["portfolio_value"]),
        "first_execution_session": curve.index.min().date().isoformat(),
        "backtest_engine_sha256": hashlib.sha256(Path(backtest_module.__file__).read_bytes()).hexdigest(),
        "last_execution_session": curve.index.max().date().isoformat(),
        "parquet_sha256": entry.parquet_sha256,
        "rows": len(bars),
        "strategy_fingerprint": runner_fingerprint,
        "strategy_id": strategy.spec.strategy_id,
        "strategy_implementation_sha256": implementation_sha256(),
        "total_transaction_costs": float(curve["transaction_costs"].sum()),
        "total_turnover": float(curve["turnover"].sum()),
        "universe_sha256": universe_fingerprint(),
    }
    print(json.dumps(payload, sort_keys=True))
    return 0


def dry_run_command(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    data_payload = args.bars.read_bytes()
    bars = pd.read_csv(io.BytesIO(data_payload))
    market_date = date.fromisoformat(args.market_date)
    expected_symbols = normalize_expected_symbols(args.symbols)
    digest = canonical_bars_sha256(bars)
    data_artifact = DataArtifactRef(
        dataset="local_csv",
        data_version=f"sha256-{digest[:16]}",
        sha256=digest,
        payload_sha256=hashlib.sha256(data_payload).hexdigest(),
        provenance_sha256=_json_sha256(
            {"source": "local_csv", "canonicalization_version": 1, "expected_symbols": expected_symbols}
        ),
        expected_symbols=expected_symbols,
    )
    target_weights = _target_weights(
        args.strategy,
        bars,
        expected_symbols,
        settings,
        lookback=args.lookback,
    )
    decision_ts = default_decision_timestamp(market_date)
    plan = build_research_plan(
        strategy_id=args.strategy,
        strategy_version="v2",
        market_date=market_date,
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_artifact=data_artifact,
        bars=bars,
        data_payload=data_payload,
        data_payload_format="csv",
        provenance={"source": "local_csv", "canonicalization_version": 1, "expected_symbols": expected_symbols},
        target_weights=target_weights,
        settings=settings,
    )
    snapshot = _read_portfolio_snapshot(args.portfolio_snapshot)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=args.bootstrap)
    factors = build_factor_snapshots(plan, bars)
    bundle = persist_dry_run(
        plan,
        snapshot,
        approval,
        settings,
        Ledger(settings.db_path),
        factor_snapshots=factors,
    )
    print(
        json.dumps(
            {
                "bundle_id": str(bundle.bundle_id),
                "plan_id": str(plan.plan_id),
                "approval_id": str(approval.approval_id),
                "allowed": approval.allowed,
                "turnover": str(approval.turnover),
                "client_order_ids": [intent.client_order_id for intent in bundle.intents],
            },
            sort_keys=True,
        )
    )
    return 0


def plan_command(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    catalog = LocalDataCatalog(settings.data_path)
    entry, bars, data_payload = catalog.read_verified_version(dataset=args.dataset, data_version=args.data_version)
    expected_symbols = entry.expected_symbols
    market_date = date.fromisoformat(args.market_date)
    weights = _target_weights(
        args.strategy,
        bars,
        expected_symbols,
        settings,
        lookback=args.lookback,
    )
    decision_ts = default_decision_timestamp(market_date)
    plan = build_research_plan(
        strategy_id=args.strategy,
        strategy_version="v2",
        market_date=market_date,
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_artifact=DataArtifactRef(
            dataset=entry.dataset,
            data_version=entry.data_version,
            sha256=entry.sha256,
            payload_sha256=entry.parquet_sha256,
            provenance_sha256=_json_sha256(entry.provenance),
            canonicalization_version=entry.canonicalization_version,
            expected_symbols=entry.expected_symbols,
            universe_policy=entry.universe_policy,
        ),
        bars=bars,
        data_payload=data_payload,
        data_payload_format="parquet",
        provenance=entry.provenance,
        target_weights=weights,
        settings=settings,
    )
    factors = build_factor_snapshots(plan, bars)
    Ledger(settings.db_path).record_research_plan(plan, factors)
    print(plan.model_dump_json())
    return 0


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def ingest_command(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    reader = AlpacaDailyBarsReader.from_env()
    entry = reader.ingest(
        LocalDataCatalog(settings.data_path),
        symbols=args.symbols,
        start=_parse_utc(args.start),
        end=_parse_utc(args.end),
        data_version=args.data_version,
    )
    print(entry.model_dump_json())
    return 0


def ledger_command(_: argparse.Namespace) -> int:
    ledger = Ledger(Settings.from_env().db_path)
    ledger.verify_integrity()
    print(json.dumps({"plans": ledger.plans(), "approvals": ledger.approvals()}, sort_keys=True))
    return 0


def _record_run_attempt(
    *,
    command: str,
    started_at: datetime,
    outcome: Literal["completed", "failed"],
    error: Exception | None = None,
) -> None:
    attempt = RunAttempt(
        attempt_id=uuid4(),
        command=command,
        started_at=started_at,
        finished_at=datetime.now(timezone.utc),
        outcome=outcome,
        error_type=type(error).__name__ if error else None,
        error_message=str(error) if error else None,
    )
    Ledger(Settings.from_env().db_path).record_run_attempt(attempt)



def web_command(args: argparse.Namespace) -> int:
    """Serve the local V2.1 evidence and agent-log dashboard on loopback only."""
    import uvicorn

    uvicorn.run(
        "quant_trading.web.app:create_app",
        factory=True,
        host="127.0.0.1",
        port=args.port,
        access_log=False,
    )
    return 0


def agent_log_command(args: argparse.Namespace) -> int:
    """Append or list local Codex/agent activity logs without contacting vendors."""
    from .web.agent_log import AgentLogStore

    settings = Settings.from_env()
    store = AgentLogStore(settings.data_path / "agent-control.sqlite3")
    if args.agent_action == "list-sessions":
        print(json.dumps({"sessions": store.list_sessions(limit=args.limit)}, sort_keys=True, indent=2))
        return 0
    if args.agent_action == "open":
        session = store.create_session(title=args.title, source=args.source, metadata={})
        print(json.dumps(session, sort_keys=True, indent=2))
        return 0
    if args.agent_action == "append":
        event = store.append_event(
            args.session_id,
            role=args.role,
            event_type=args.event_type,
            summary=args.summary,
            detail=json.loads(args.detail) if args.detail else {},
            artifact_paths=args.artifact or [],
        )
        print(json.dumps(event, sort_keys=True, indent=2))
        return 0
    if args.agent_action == "close":
        session = store.close_session(args.session_id, status=args.status)
        print(json.dumps(session, sort_keys=True, indent=2))
        return 0
    if args.agent_action == "show":
        shown = store.get_session(args.session_id)
        if shown is None:
            raise DataValidationError(f"unknown agent session: {args.session_id}")
        events = store.list_events(args.session_id, limit=args.limit)
        print(json.dumps({"session": shown, "events": events}, sort_keys=True, indent=2))
        return 0
    raise DataValidationError(f"unsupported agent-log action: {args.agent_action}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="quant", description="V1.2 research and dry-run evidence CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backtest = subparsers.add_parser("backtest")
    backtest.add_argument("--bars", type=Path, required=True)
    backtest.add_argument("--symbols", nargs="+", required=True)
    backtest.add_argument("--strategy", choices=("equal-weight", "momentum"), default="equal-weight")
    backtest.set_defaults(func=backtest_command)

    backtest_v2 = subparsers.add_parser("backtest-v2")
    backtest_v2.add_argument("--dataset", required=True)
    backtest_v2.add_argument("--data-version", required=True)
    backtest_v2.set_defaults(func=backtest_v2_command)

    dry_run = subparsers.add_parser("dry-run")
    dry_run.add_argument("--bars", type=Path, required=True)
    dry_run.add_argument("--market-date", required=True)
    dry_run.add_argument("--strategy", choices=("equal-weight", "momentum"), default="equal-weight")
    dry_run.add_argument("--lookback", type=int, default=20)
    dry_run.add_argument("--symbols", nargs="+", required=True)
    dry_run.add_argument("--portfolio-snapshot", type=Path, required=True)
    dry_run.add_argument("--bootstrap", action="store_true")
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

    web = subparsers.add_parser("web", help="serve the local V2.1 evidence and agent-log dashboard")
    web.add_argument("--port", type=int, choices=range(1024, 65536), default=8000, metavar="PORT")
    web.set_defaults(func=web_command)

    agent = subparsers.add_parser("agent-log", help="record or inspect local Codex/agent activity logs")
    agent_sub = agent.add_subparsers(dest="agent_action", required=True)
    list_sessions = agent_sub.add_parser("list-sessions")
    list_sessions.add_argument("--limit", type=int, default=50)
    list_sessions.set_defaults(func=agent_log_command)
    open_session = agent_sub.add_parser("open")
    open_session.add_argument("--title", required=True)
    open_session.add_argument("--source", default="codex", choices=["codex", "cli", "human", "system"])
    open_session.set_defaults(func=agent_log_command)
    append = agent_sub.add_parser("append")
    append.add_argument("--session-id", required=True)
    append.add_argument("--role", default="assistant", choices=["user", "assistant", "system", "tool"])
    append.add_argument("--event-type", required=True)
    append.add_argument("--summary", required=True)
    append.add_argument("--detail", default="")
    append.add_argument("--artifact", action="append", default=[])
    append.set_defaults(func=agent_log_command)
    close = agent_sub.add_parser("close")
    close.add_argument("--session-id", required=True)
    close.add_argument("--status", default="completed", choices=["completed", "failed", "cancelled"])
    close.set_defaults(func=agent_log_command)
    show = agent_sub.add_parser("show")
    show.add_argument("--session-id", required=True)
    show.add_argument("--limit", type=int, default=200)
    show.set_defaults(func=agent_log_command)

    args = parser.parse_args()
    handler = cast(Callable[[argparse.Namespace], int], args.func)
    started_at = datetime.now(timezone.utc)
    try:
        result = handler(args)
    except Exception as error:
        with suppress(Exception):
            _record_run_attempt(command=args.command, started_at=started_at, outcome="failed", error=error)
        raise
    _record_run_attempt(command=args.command, started_at=started_at, outcome="completed")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
