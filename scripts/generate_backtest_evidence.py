#!/usr/bin/env python3
"""Render deterministic daily-backtest evidence for a fixed CSV fixture."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

import pandas as pd

from quant_trading.config import Settings
from quant_trading.data.validation import canonical_bars_sha256, normalize_expected_symbols
from quant_trading.errors import InsufficientHistoryError
from quant_trading.research.backtest import DailyEventBacktester, StrategyContext, StrategyDecision
from quant_trading.strategy.benchmarks import equal_weight, momentum_shadow_weights

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
INITIAL_CAPITAL = Decimal("100000")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as input_file:
        for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_head() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=False,
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else "unavailable"


def _metrics(curve: pd.DataFrame) -> dict[str, Decimal | int]:
    values = pd.Series(curve["portfolio_value"], dtype="float64")
    drawdown = values.div(values.cummax()).sub(1).min()
    return {
        "execution_sessions": len(curve),
        "final_value": Decimal(str(values.iloc[-1])),
        "total_return": Decimal(str(values.iloc[-1])) / INITIAL_CAPITAL - Decimal("1"),
        "max_drawdown": Decimal(str(drawdown)),
        "gross_turnover": Decimal(str(curve["turnover"].sum())),
        "costs": Decimal(str(curve["transaction_costs"].sum())),
    }


def _strategy(name: str, symbols: tuple[str, ...], settings: Settings):
    gross = min(settings.max_gross_exposure, settings.max_single_name_weight * Decimal(len(symbols)))
    if name == "Equal weight":
        return lambda _: StrategyDecision.rebalance(
            equal_weight(list(symbols), gross),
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


def render_markdown(bars_path: Path, symbols: Sequence[str]) -> str:
    """Return a self-identifying deterministic replay report for a CSV fixture."""
    expected_symbols = normalize_expected_symbols(symbols)
    bars = pd.read_csv(bars_path)
    settings = Settings()
    backtester = DailyEventBacktester(
        initial_capital=INITIAL_CAPITAL,
        slippage_bps=settings.slippage_bps,
        commission_per_share=settings.commission_per_share,
        commission_minimum=settings.commission_minimum,
    )
    rows: list[str] = []
    for name in ("Equal weight", "Momentum shadow"):
        result = backtester.run(bars, _strategy(name, expected_symbols, settings), expected_symbols=expected_symbols)
        metric = _metrics(result.equity_curve)
        rows.append(
            "| {name} | {execution_sessions} | ${final_value:.2f} | {total_return:.4%} | "
            "{max_drawdown:.4%} | {gross_turnover:.4f}x | ${costs:.2f} |".format(name=name, **metric)
        )

    fixture_name = bars_path.name
    return "\n".join(
        [
            "## Deterministic synthetic replay",
            "",
            "Regenerate this section with:",
            "",
            "```bash",
            ".venv/bin/python scripts/generate_backtest_evidence.py \\",
            f"  --bars examples/{fixture_name} \\",
            f"  --symbols {' '.join(expected_symbols)}",
            "```",
            "",
            f"- repository HEAD: `{_git_head()}` (working tree changes are identified by the input hashes below)",
            f"- fixture: `{fixture_name}`",
            f"- CSV byte SHA-256: `{_file_sha256(bars_path)}`",
            f"- canonical logical-bar SHA-256: `{canonical_bars_sha256(bars)}`",
            f"- lockfile SHA-256: `{_file_sha256(REPOSITORY_ROOT / 'uv.lock')}`",
            f"- report-generator SHA-256: `{_file_sha256(Path(__file__))}`",
            f"- settings fingerprint: `{settings.fingerprint()}`",
            "- execution clock: calendar-provided XNYS open; signal data visible through actual D-1",
            "",
            "| Strategy | Execution sessions | Final value | Total return | Max drawdown | Gross turnover | Costs |",
            "|---|---:|---:|---:|---:|---:|---:|",
            *rows,
        ]
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bars", type=Path, required=True)
    parser.add_argument("--symbols", nargs="+", required=True)
    arguments = parser.parse_args(argv)
    print(render_markdown(arguments.bars, arguments.symbols))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
