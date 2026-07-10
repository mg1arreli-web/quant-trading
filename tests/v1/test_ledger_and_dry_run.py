from __future__ import annotations

import hashlib
import sqlite3
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from quant_trading.config import Settings
from quant_trading.data.validation import canonical_bars_sha256
from quant_trading.domain import (
    DataArtifactRef,
    DryRunBundle,
    PortfolioSnapshot,
    PositionSnapshot,
)
from quant_trading.errors import DataValidationError, OrderSubmissionDisabled, SafetyViolation
from quant_trading.execution.alpaca import AlpacaDryRunAdapter
from quant_trading.identity import sha256_json
from quant_trading.ledger import REQUIRED_TABLES, Ledger
from quant_trading.services import (
    approve_dry_run,
    build_factor_snapshots,
    build_research_plan,
    default_decision_timestamp,
    persist_dry_run,
)


def build_fixture_plan(bars, settings: Settings, target_weights=None):
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    historical = bars[bars["session"] <= "2026-01-05"]
    logical_digest = canonical_bars_sha256(historical)
    data_payload = historical.to_csv(index=False).encode()
    provenance = {"source": "fixture", "schema": 1}
    return build_research_plan(
        strategy_id="equal-weight",
        strategy_version="v2",
        market_date=date(2026, 1, 6),
        decision_ts=decision_ts,
        execution_after=decision_ts,
        data_artifact=DataArtifactRef(
            dataset="fixture-bars",
            data_version="fixture-v2",
            sha256=logical_digest,
            payload_sha256=hashlib.sha256(data_payload).hexdigest(),
            provenance_sha256=sha256_json(provenance),
            expected_symbols=("AAPL", "MSFT"),
        ),
        bars=historical,
        data_payload=data_payload,
        data_payload_format="csv",
        provenance=provenance,
        target_weights=target_weights or {"AAPL": Decimal("0.20"), "MSFT": Decimal("0.20")},
        settings=settings,
    )


def all_cash_snapshot(plan, *, include_off_target: bool = False) -> PortfolioSnapshot:
    positions = [
        PositionSnapshot(symbol="AAPL", quantity=0, reference_price=Decimal("10")),
        PositionSnapshot(symbol="MSFT", quantity=0, reference_price=Decimal("10")),
    ]
    if include_off_target:
        positions.append(PositionSnapshot(symbol="NVDA", quantity=10, reference_price=Decimal("100")))
    return PortfolioSnapshot(
        captured_at=plan.decision_ts,
        source="fixture",
        account_id="paper-test",
        account_equity=Decimal("100000"),
        positions=tuple(positions),
    )


def test_plan_approval_bundle_and_intents_are_deterministic_and_idempotent(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    plan = build_fixture_plan(bars, settings)
    snapshot = all_cash_snapshot(plan)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=True)
    factors = build_factor_snapshots(plan, bars[bars["session"] <= "2026-01-05"])
    ledger = Ledger(settings.db_path)

    first = persist_dry_run(plan, snapshot, approval, settings, ledger, factor_snapshots=factors)
    second = persist_dry_run(plan, snapshot, approval, settings, ledger, factor_snapshots=factors)

    assert first == second
    assert approval.allowed is True
    assert len(first.intents) == 2
    assert len(ledger.plans()) == 1
    assert len(ledger.approvals()) == 1
    assert all(ledger.has_order_intent(intent.client_order_id) for intent in first.intents)
    ledger.verify_integrity()


def test_off_target_current_holding_creates_liquidation_intent_and_turnover(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3", max_daily_turnover=Decimal("0.50"))
    plan = build_fixture_plan(bars, settings, target_weights={"AAPL": Decimal("0.20")})
    snapshot = all_cash_snapshot(plan, include_off_target=True)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=False)

    assert approval.turnover == Decimal("0.21")
    factors = build_factor_snapshots(plan, bars[bars["session"] <= "2026-01-05"])
    bundle = persist_dry_run(
        plan, snapshot, approval, settings, Ledger(settings.db_path), factor_snapshots=factors
    )
    liquidation = next(intent for intent in bundle.intents if intent.symbol == "NVDA")
    assert liquidation.side == "sell"
    assert liquidation.quantity == Decimal("10")
    assert liquidation.target_weight == Decimal("0")


def test_adapter_rejects_forged_approval_and_cannot_submit(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    plan = build_fixture_plan(bars, settings)
    snapshot = all_cash_snapshot(plan)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=True)
    forged = approval.model_copy(update={"turnover": Decimal("0")})
    forged_identity = approval.model_copy(update={"approval_id": uuid4()})
    forged_plan = plan.model_copy(update={"strategy_version": "forged"})
    adapter = AlpacaDryRunAdapter(settings)

    with pytest.raises(SafetyViolation, match="does not match"):
        adapter.build_intents(plan, snapshot, forged)
    with pytest.raises(SafetyViolation, match="approval identity"):
        adapter.build_intents(plan, snapshot, forged_identity)
    with pytest.raises(SafetyViolation, match="research plan identity"):
        adapter.build_intents(forged_plan, snapshot, approval)

    intent = adapter.build_intents(plan, snapshot, approval)[0]
    with pytest.raises(OrderSubmissionDisabled):
        adapter.submit_order(intent)


def test_blocked_approval_persists_without_intents(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    plan = build_fixture_plan(bars, settings)
    snapshot = all_cash_snapshot(plan)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=False)

    factors = build_factor_snapshots(plan, bars[bars["session"] <= "2026-01-05"])
    bundle = persist_dry_run(
        plan, snapshot, approval, settings, Ledger(settings.db_path), factor_snapshots=factors
    )

    assert approval.allowed is False
    assert bundle.intents == ()


def test_foreign_keys_are_enabled_on_every_ledger_connection(tmp_path) -> None:
    ledger = Ledger(tmp_path / "ledger-v2.sqlite3")
    with ledger._connection() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO order_intents(client_order_id, bundle_id, approval_id, plan_id, symbol, payload)
                VALUES ('orphan', 'missing', 'missing', 'missing', 'AAPL', '{}')
                """
            )
        connection.rollback()
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_public_api_rejects_standalone_intent_persistence(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    plan = build_fixture_plan(bars, settings)
    snapshot = all_cash_snapshot(plan)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=True)
    intent = AlpacaDryRunAdapter(settings).build_intents(plan, snapshot, approval)[0]

    with pytest.raises(SafetyViolation, match="atomic dry-run bundle"):
        Ledger(settings.db_path).record_order_intent(intent)


def test_bundle_write_rolls_back_every_new_record_on_intent_failure(tmp_path, bars, monkeypatch) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    ledger = Ledger(settings.db_path)
    plan = build_fixture_plan(bars, settings)
    snapshot = all_cash_snapshot(plan)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=True)
    factors = build_factor_snapshots(plan, bars[bars["session"] <= "2026-01-05"])
    original_insert = Ledger._insert_immutable

    def fail_on_intent(connection, **kwargs):
        if kwargs["table"] == "order_intents":
            raise ValueError("simulated intent persistence failure")
        return original_insert(connection, **kwargs)

    monkeypatch.setattr(Ledger, "_insert_immutable", staticmethod(fail_on_intent))
    with pytest.raises(ValueError, match="simulated intent"):
        persist_dry_run(plan, snapshot, approval, settings, ledger, factor_snapshots=factors)

    assert len(ledger.plans()) == 0
    assert len(ledger.approvals()) == 0


def test_ledger_revalidates_and_rejects_unique_forged_intent(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    ledger = Ledger(settings.db_path)
    plan = build_fixture_plan(bars, settings)
    snapshot = all_cash_snapshot(plan)
    approval = approve_dry_run(plan, snapshot, settings, bootstrap=True)
    factors = build_factor_snapshots(plan, bars[bars["session"] <= "2026-01-05"])
    intents = AlpacaDryRunAdapter(settings).build_intents(plan, snapshot, approval)
    forged_intent = intents[0].model_copy(update={"quantity": intents[0].quantity + 1})
    forged_intents = (forged_intent, *intents[1:])
    forged_bundle = DryRunBundle(
        bundle_id=DryRunBundle.deterministic_id(approval.approval_id, forged_intents),
        plan=plan,
        portfolio_snapshot=snapshot,
        approval=approval,
        factor_snapshots=factors,
        intents=forged_intents,
    )

    with pytest.raises(SafetyViolation, match="intents do not match"):
        ledger.record_dry_run_bundle(forged_bundle, settings)
    assert ledger.plans() == []
    assert ledger.approvals() == []


def test_revised_plan_same_strategy_and_date_is_stored_by_immutable_id(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    ledger = Ledger(settings.db_path)
    first = build_fixture_plan(bars, settings)
    revised = build_fixture_plan(bars, settings, target_weights={"AAPL": Decimal("0.10")})

    ledger.record_research_plan(first)
    ledger.record_research_plan(revised)

    assert len(ledger.plans()) == 2


def test_schema_v1_database_is_refused_with_clear_message(tmp_path) -> None:
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE schema_meta(version INTEGER NOT NULL)")
        connection.execute("INSERT INTO schema_meta(version) VALUES (1)")

    with pytest.raises(DataValidationError, match="new ledger-v2 path"):
        Ledger(path)


def test_constraint_free_database_labeled_v2_is_rejected(tmp_path) -> None:
    path = tmp_path / "forged-v2.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE schema_meta(version INTEGER)")
        connection.execute("INSERT INTO schema_meta(version) VALUES (2)")
        for table in REQUIRED_TABLES.difference({"schema_meta"}):
            connection.execute(f'CREATE TABLE "{table}" (payload TEXT)')

    with pytest.raises(DataValidationError, match="incompatible schema"):
        Ledger(path)
