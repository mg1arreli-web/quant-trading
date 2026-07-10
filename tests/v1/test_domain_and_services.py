from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from quant_trading.config import Settings
from quant_trading.domain import FactorSnapshot
from quant_trading.errors import FutureDataError
from quant_trading.ledger import Ledger
from quant_trading.services import build_plan, default_decision_timestamp, persist_dry_run


def test_factor_snapshot_requires_timezone_aware_timestamps() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FactorSnapshot(
            strategy_id="x",
            symbol="AAPL",
            market_date=date(2026, 1, 6),
            decision_ts=datetime(2026, 1, 6),
            available_at=datetime(2026, 1, 5),
            data_version="fixture",
            values={"score": Decimal("1")},
        )


def test_build_plan_rejects_a_future_bar(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    historical = bars[bars["session"] <= "2026-01-05"].copy()
    historical.loc[historical.index[0], "available_at"] = datetime(2026, 1, 7, tzinfo=timezone.utc)
    with pytest.raises(FutureDataError):
        build_plan(
            strategy_id="x",
            strategy_version="v1",
            market_date=date(2026, 1, 6),
            decision_ts=default_decision_timestamp(date(2026, 1, 6)),
            execution_after=default_decision_timestamp(date(2026, 1, 6)),
            data_version="fixture",
            bars=historical,
            target_weights={"AAPL": Decimal("0.10")},
            settings=settings,
        )


def test_build_plan_rejects_stale_latest_session(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    stale = bars[bars["session"] <= "2026-01-02"]
    with pytest.raises(Exception, match="stale"):
        build_plan(
            strategy_id="x",
            strategy_version="v1",
            market_date=date(2026, 1, 6),
            decision_ts=default_decision_timestamp(date(2026, 1, 6)),
            execution_after=default_decision_timestamp(date(2026, 1, 6)),
            data_version="fixture",
            bars=stale,
            target_weights={"AAPL": Decimal("0.10")},
            settings=settings,
        )


def test_blocked_plan_persists_but_generates_no_intents(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    plan = build_plan(
        strategy_id="x",
        strategy_version="v1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture",
        bars=bars[bars["session"] <= "2026-01-05"],
        target_weights={"AAPL": Decimal("0.21")},
        settings=settings,
    )
    assert plan.status == "blocked"
    ledger = Ledger(settings.db_path)
    assert (
        persist_dry_run(
            plan,
            {"AAPL": Decimal("10")},
            settings,
            ledger,
            account_equity=Decimal("100000"),
            current_quantities={},
        )
        == []
    )
    assert len(ledger.plans()) == 1


def test_plan_id_does_not_depend_on_local_output_paths(tmp_path, bars) -> None:
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    historical = bars[bars["session"] <= "2026-01-05"]
    common = {
        "strategy_id": "x",
        "strategy_version": "v1",
        "market_date": date(2026, 1, 6),
        "decision_ts": decision_ts,
        "execution_after": decision_ts,
        "data_version": "fixture",
        "bars": historical,
        "target_weights": {"AAPL": Decimal("0.10")},
    }
    first = build_plan(settings=Settings(db_path=tmp_path / "a.sqlite3"), **common)
    second = build_plan(settings=Settings(db_path=tmp_path / "b.sqlite3"), **common)

    assert first.plan_id == second.plan_id
    assert first.config_hash == second.config_hash


def test_factor_snapshot_rejects_future_availability() -> None:
    with pytest.raises(ValueError, match="available_at"):
        FactorSnapshot(
            strategy_id="x",
            symbol="AAPL",
            market_date=date(2026, 1, 6),
            decision_ts=datetime(2026, 1, 6, 14, 30, tzinfo=timezone.utc),
            available_at=datetime(2026, 1, 6, 14, 31, tzinfo=timezone.utc),
            data_version="fixture",
            values={"score": Decimal("1")},
        )


def test_build_plan_rejects_non_session_execution_date(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    historical = bars[bars["session"] <= "2026-01-02"]
    sunday = date(2026, 1, 4)
    with pytest.raises(Exception, match="not an NYSE session"):
        build_plan(
            strategy_id="x",
            strategy_version="v1",
            market_date=sunday,
            decision_ts=default_decision_timestamp(sunday),
            execution_after=default_decision_timestamp(sunday),
            data_version="fixture",
            bars=historical,
            target_weights={"AAPL": Decimal("0.10")},
            settings=settings,
        )
