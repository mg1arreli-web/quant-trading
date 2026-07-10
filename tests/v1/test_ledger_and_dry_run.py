from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from quant_trading.config import Settings
from quant_trading.errors import DuplicateRunError, OrderSubmissionDisabled
from quant_trading.execution.alpaca import AlpacaDryRunAdapter
from quant_trading.ledger import Ledger
from quant_trading.services import build_plan, default_decision_timestamp, persist_dry_run
from quant_trading.strategy.benchmarks import equal_weight


def test_ledger_run_lease_is_unique(tmp_path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    market_date = date(2026, 1, 6)
    ledger.acquire_lease("plan", market_date)

    with pytest.raises(DuplicateRunError):
        ledger.acquire_lease("plan", market_date)


def test_plan_and_dry_run_order_ids_are_deterministic_and_idempotent(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    historical = bars[bars["session"] <= "2026-01-05"].copy()
    weights = equal_weight(["AAPL", "MSFT"], Decimal("0.20"))
    plan_one = build_plan(
        strategy_id="equal_weight_benchmark",
        strategy_version="v1.1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture-v1",
        bars=historical,
        target_weights=weights,
        settings=settings,
    )
    plan_two = build_plan(
        strategy_id="equal_weight_benchmark",
        strategy_version="v1.1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture-v1",
        bars=historical,
        target_weights=weights,
        settings=settings,
    )
    assert plan_one.model_dump(mode="json") == plan_two.model_dump(mode="json")

    ledger = Ledger(settings.db_path)
    prices = {"AAPL": Decimal("10"), "MSFT": Decimal("10")}
    first = persist_dry_run(
        plan_one,
        prices,
        settings,
        ledger,
        account_equity=Decimal("100000"),
        current_quantities={},
    )
    second = persist_dry_run(
        plan_two,
        prices,
        settings,
        ledger,
        account_equity=Decimal("100000"),
        current_quantities={},
    )

    assert first == second
    assert len(first) == 2
    assert len(ledger.plans()) == 1


def test_dry_run_adapter_cannot_submit_any_order(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    plan = build_plan(
        strategy_id="equal_weight_benchmark",
        strategy_version="v1.1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture-v1",
        bars=bars[bars["session"] <= "2026-01-05"],
        target_weights={"AAPL": Decimal("0.10")},
        settings=settings,
    )
    adapter = AlpacaDryRunAdapter(settings)
    intent = adapter.build_intents(
        plan,
        {"AAPL": Decimal("10")},
        current_quantities={},
        account_equity=Decimal("100000"),
    )[0]

    with pytest.raises(OrderSubmissionDisabled):
        adapter.submit_order(intent)


def test_different_plan_for_same_strategy_date_is_rejected(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    historical = bars[bars["session"] <= "2026-01-05"]
    common = {
        "strategy_id": "equal_weight_benchmark",
        "strategy_version": "v1.1",
        "market_date": date(2026, 1, 6),
        "decision_ts": decision_ts,
        "execution_after": decision_ts,
        "data_version": "fixture-v1",
        "bars": historical,
        "settings": settings,
    }
    first = build_plan(target_weights={"AAPL": Decimal("0.10")}, **common)
    second = build_plan(target_weights={"AAPL": Decimal("0.20")}, **common)
    ledger = Ledger(settings.db_path)
    ledger.record_plan(first)

    with pytest.raises(ValueError, match="different plan"):
        ledger.record_plan(second)


def test_factor_snapshot_is_immutable_and_idempotent(tmp_path) -> None:
    from datetime import datetime, timezone

    from quant_trading.domain import FactorSnapshot

    ledger = Ledger(tmp_path / "ledger.sqlite3")
    snapshot = FactorSnapshot(
        strategy_id="momentum_shadow",
        symbol="AAPL",
        market_date=date(2026, 1, 6),
        decision_ts=datetime(2026, 1, 6, 14, 30, tzinfo=timezone.utc),
        available_at=datetime(2026, 1, 5, 23, 59, tzinfo=timezone.utc),
        data_version="fixture-v1",
        values={"momentum": Decimal("0.12")},
    )
    ledger.record_factor_snapshot(snapshot)
    ledger.record_factor_snapshot(snapshot)

    with pytest.raises(ValueError, match="different factor snapshot"):
        ledger.record_factor_snapshot(snapshot.model_copy(update={"values": {"momentum": Decimal("0.13")}}))


def test_dry_run_adapter_requires_explicit_positive_account_equity(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    plan = build_plan(
        strategy_id="equal_weight_benchmark",
        strategy_version="v1.1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture-v1",
        bars=bars[bars["session"] <= "2026-01-05"],
        target_weights={"AAPL": Decimal("0.10")},
        settings=settings,
    )

    with pytest.raises(ValueError, match="account_equity"):
        AlpacaDryRunAdapter(settings).build_intents(
            plan,
            {"AAPL": Decimal("10")},
            current_quantities={},
            account_equity=Decimal("0"),
        )


def test_dry_run_adapter_rejects_blocked_plan(tmp_path, bars) -> None:
    from quant_trading.errors import SafetyViolation

    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    blocked = build_plan(
        strategy_id="equal_weight_benchmark",
        strategy_version="v1.1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture-v1",
        bars=bars[bars["session"] <= "2026-01-05"],
        target_weights={"AAPL": Decimal("0.21")},
        settings=settings,
    )

    with pytest.raises(SafetyViolation, match="blocked"):
        AlpacaDryRunAdapter(settings).build_intents(
            blocked,
            {"AAPL": Decimal("10")},
            current_quantities={},
            account_equity=Decimal("100000"),
        )


def test_client_order_id_is_tied_to_plan_and_symbol_not_price(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    plan = build_plan(
        strategy_id="equal_weight_benchmark",
        strategy_version="v1.1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture-v1",
        bars=bars[bars["session"] <= "2026-01-05"],
        target_weights={"AAPL": Decimal("0.10")},
        settings=settings,
    )
    adapter = AlpacaDryRunAdapter(settings)
    first = adapter.build_intents(
        plan, {"AAPL": Decimal("10")}, current_quantities={}, account_equity=Decimal("100000")
    )[0]
    second = adapter.build_intents(
        plan, {"AAPL": Decimal("20")}, current_quantities={}, account_equity=Decimal("100000")
    )[0]

    assert first.client_order_id == second.client_order_id
    assert first.quantity != second.quantity


def test_dry_run_rejects_changed_intent_under_same_plan(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger.sqlite3")
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    plan = build_plan(
        strategy_id="equal_weight_benchmark",
        strategy_version="v1.1",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_version="fixture-v1",
        bars=bars[bars["session"] <= "2026-01-05"],
        target_weights={"AAPL": Decimal("0.10")},
        settings=settings,
    )
    ledger = Ledger(settings.db_path)
    persist_dry_run(
        plan,
        {"AAPL": Decimal("10")},
        settings,
        ledger,
        account_equity=Decimal("100000"),
        current_quantities={},
    )

    with pytest.raises(ValueError, match="different order intent"):
        persist_dry_run(
            plan,
            {"AAPL": Decimal("20")},
            settings,
            ledger,
            account_equity=Decimal("100000"),
            current_quantities={},
        )
