"""Retired legacy live-trading entry point.

The former script contained a direct HTTP execution path. V1.1 replaces that
workflow with deterministic backtests and dry-run order intents, so no broker
order can be submitted through this module.
"""

from __future__ import annotations


def run_daily_cycle() -> None:
    """Reject the legacy live path unconditionally."""
    raise RuntimeError(
        "Legacy live trading is disabled. Use the V1.1 `quant backtest` and `quant dry-run` commands instead."
    )


if __name__ == "__main__":
    run_daily_cycle()
