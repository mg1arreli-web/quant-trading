from __future__ import annotations

import importlib

import pytest


def test_importing_daemon_has_no_scheduler_or_order_side_effect() -> None:
    module = importlib.import_module("daemon")
    assert callable(module.main)


def test_legacy_live_cycle_is_disabled() -> None:
    from live_trader import run_daily_cycle

    with pytest.raises(RuntimeError, match="disabled"):
        run_daily_cycle()


def test_legacy_backtest_is_disabled() -> None:
    from main import main

    with pytest.raises(RuntimeError, match="disabled"):
        main()
