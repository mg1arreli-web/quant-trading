from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from quant_trading.config import Settings
from quant_trading.data.validation import canonical_bars_sha256
from quant_trading.domain import (
    DataArtifactRef,
    FactorSnapshot,
    FactorValue,
    PortfolioSnapshot,
    PositionSnapshot,
)
from quant_trading.errors import DataValidationError, FutureDataError, SafetyViolation
from quant_trading.identity import sha256_json
from quant_trading.services import (
    approve_dry_run,
    build_factor_snapshots,
    build_research_plan,
    config_hash,
    default_decision_timestamp,
)

FIXTURE_PROVENANCE = {"source": "fixture", "schema": 1}


def artifact(
    digest: str = "a" * 64,
    *,
    payload_digest: str | None = None,
    provenance_digest: str | None = None,
) -> DataArtifactRef:
    return DataArtifactRef(
        dataset="fixture-bars",
        data_version="fixture-v2",
        sha256=digest,
        payload_sha256=payload_digest or digest,
        provenance_sha256=provenance_digest or sha256_json(FIXTURE_PROVENANCE),
        expected_symbols=("MSFT", "AAPL"),
    )


def make_plan(fixture_bars, settings: Settings, **updates):
    decision_ts = default_decision_timestamp(date(2026, 1, 6))
    values = {
        "strategy_id": "equal-weight",
        "strategy_version": "v2",
        "market_date": date(2026, 1, 6),
        "decision_ts": decision_ts,
        "execution_after": decision_ts,
        "bars": fixture_bars[fixture_bars["session"] <= "2026-01-05"],
        "target_weights": {"AAPL": Decimal("0.20")},
        "settings": settings,
    }
    values.update(updates)
    values.setdefault("provenance", FIXTURE_PROVENANCE)
    values.setdefault("data_payload", values["bars"].to_csv(index=False).encode())
    values.setdefault("data_payload_format", "csv")
    if "data_artifact" not in updates:
        values["data_artifact"] = artifact(
            canonical_bars_sha256(values["bars"]),
            payload_digest=hashlib.sha256(values["data_payload"]).hexdigest(),
            provenance_digest=sha256_json(values["provenance"]),
        )
    return build_research_plan(**values)


def test_factor_snapshot_requires_timezone_aware_timestamps() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FactorSnapshot(
            strategy_id="x",
            symbol="AAPL",
            market_date=date(2026, 1, 6),
            decision_ts=datetime(2026, 1, 6),
            available_at=datetime(2026, 1, 5),
            data_version="fixture",
            values=(FactorValue(name="score", value=Decimal("1")),),
        )


def test_build_research_plan_rejects_future_and_stale_data(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    future = bars[bars["session"] <= "2026-01-05"].copy()
    future.loc[future.index[0], "available_at"] = datetime(2026, 1, 7, tzinfo=timezone.utc)
    with pytest.raises(FutureDataError):
        make_plan(bars, settings, bars=future)

    stale = bars[bars["session"] <= "2026-01-02"]
    with pytest.raises(DataValidationError, match="stale"):
        make_plan(bars, settings, bars=stale)


def test_research_plan_rejects_unknown_universe_and_static_risk_violation(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    with pytest.raises(DataValidationError, match="outside expected universe"):
        make_plan(bars, settings, target_weights={"NVDA": Decimal("0.10")})
    with pytest.raises(SafetyViolation, match="static risk"):
        make_plan(bars, settings, target_weights={"AAPL": Decimal("0.21")})


def test_plan_identity_binds_data_targets_and_not_local_paths(tmp_path, bars) -> None:
    first = make_plan(bars, Settings(db_path=tmp_path / "one.sqlite3"))
    same = make_plan(bars, Settings(db_path=tmp_path / "two.sqlite3"))
    changed_data = make_plan(
        bars,
        Settings(db_path=tmp_path / "three.sqlite3"),
        provenance={"source": "fixture", "schema": 2},
    )
    changed_target = make_plan(
        bars,
        Settings(db_path=tmp_path / "four.sqlite3"),
        target_weights={"AAPL": Decimal("0.10")},
    )

    assert first.plan_id == same.plan_id
    assert first.plan_id != changed_data.plan_id
    assert first.plan_id != changed_target.plan_id
    assert config_hash(Settings(db_path=tmp_path / "five.sqlite3")) == first.config_hash


def test_plan_identity_ignores_target_order_and_decimal_scale(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    first = make_plan(
        bars,
        settings,
        target_weights={"AAPL": Decimal("0.20"), "MSFT": Decimal("0.10")},
    )
    reordered = make_plan(
        bars,
        settings,
        target_weights={"MSFT": Decimal("0.100"), "AAPL": Decimal("0.2")},
    )

    assert first.plan_id == reordered.plan_id


def test_build_research_plan_binds_exact_content_and_universe(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    with pytest.raises(DataValidationError, match="data-artifact digest"):
        make_plan(bars, settings, data_artifact=artifact("b" * 64))

    unexpected = bars[bars["session"] <= "2026-01-05"].copy()
    extra = unexpected.iloc[-1].copy()
    extra["symbol"] = "NVDA"
    unexpected.loc[len(unexpected)] = extra
    with pytest.raises(DataValidationError, match="unexpected symbols.*NVDA"):
        make_plan(bars, settings, bars=unexpected)


def test_build_research_plan_rejects_mismatched_payload_and_provenance(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    historical = bars[bars["session"] <= "2026-01-05"]
    data_payload = historical.to_csv(index=False).encode()
    payload_digest = hashlib.sha256(data_payload).hexdigest()

    with pytest.raises(DataValidationError, match="data payload"):
        make_plan(
            bars,
            settings,
            data_artifact=artifact(
                canonical_bars_sha256(historical),
                payload_digest="a" * 64,
                provenance_digest=sha256_json(FIXTURE_PROVENANCE),
            ),
        )
    with pytest.raises(DataValidationError, match="provenance"):
        make_plan(
            bars,
            settings,
            data_artifact=artifact(
                canonical_bars_sha256(historical),
                payload_digest=payload_digest,
                provenance_digest="b" * 64,
            ),
        )


def test_build_research_plan_rejects_undecodable_payload(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    historical = bars[bars["session"] <= "2026-01-05"]
    data_payload = b"not a CSV payload"

    with pytest.raises(DataValidationError, match="cannot be decoded"):
        make_plan(
            bars,
            settings,
            data_payload=data_payload,
            data_artifact=artifact(
                canonical_bars_sha256(historical),
                payload_digest=hashlib.sha256(data_payload).hexdigest(),
                provenance_digest=sha256_json(FIXTURE_PROVENANCE),
            ),
        )
def test_factor_snapshots_reject_different_data_content(tmp_path, bars) -> None:
    plan = make_plan(bars, Settings(db_path=tmp_path / "ledger-v2.sqlite3"))
    altered = bars[bars["session"] <= "2026-01-05"].copy()
    altered.loc[altered.index[0], "close"] = 999

    with pytest.raises(DataValidationError, match="verified data artifact"):
        build_factor_snapshots(plan, altered)


def test_factor_snapshots_require_the_plan_previous_session(tmp_path, bars) -> None:
    plan = make_plan(bars, Settings(db_path=tmp_path / "ledger-v2.sqlite3"))
    stale = bars[bars["session"] <= "2026-01-02"]

    with pytest.raises(DataValidationError, match="actual previous XNYS session"):
        build_factor_snapshots(plan, stale)


def test_build_factor_snapshots_records_zero_weight_universe_members(tmp_path, bars) -> None:
    plan = make_plan(bars, Settings(db_path=tmp_path / "ledger-v2.sqlite3"))
    snapshots = build_factor_snapshots(plan, bars[bars["session"] <= "2026-01-05"])

    assert [snapshot.symbol for snapshot in snapshots] == ["AAPL", "MSFT"]
    assert snapshots[0].values[0].value == Decimal("0.20")
    assert snapshots[1].values[0].value == Decimal("0")


def test_approval_blocks_stale_snapshot_and_requires_explicit_bootstrap(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    plan = make_plan(
        bars,
        settings,
        target_weights={"AAPL": Decimal("0.20"), "MSFT": Decimal("0.20")},
    )
    positions = (
        PositionSnapshot(symbol="AAPL", quantity=0, reference_price=Decimal("10")),
        PositionSnapshot(symbol="MSFT", quantity=0, reference_price=Decimal("10")),
    )
    fresh = PortfolioSnapshot(
        captured_at=plan.decision_ts,
        source="fixture",
        account_id="paper-test",
        account_equity=Decimal("100000"),
        positions=positions,
    )
    regular = approve_dry_run(plan, fresh, settings, bootstrap=False)
    bootstrap = approve_dry_run(plan, fresh, settings, bootstrap=True)

    assert regular.allowed is False
    assert regular.turnover == Decimal("0.40")
    assert bootstrap.allowed is True

    stale = fresh.model_copy(
        update={"captured_at": plan.decision_ts - timedelta(minutes=settings.max_portfolio_snapshot_age_minutes + 1)}
    )
    stale_approval = approve_dry_run(plan, stale, settings, bootstrap=True)
    assert stale_approval.allowed is False
    assert any(event.rule_name == "portfolio_snapshot_stale" for event in stale_approval.events)


def test_approval_requires_explicit_snapshot_entry_for_every_universe_symbol(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    plan = make_plan(bars, settings)
    incomplete = PortfolioSnapshot(
        captured_at=plan.decision_ts,
        source="fixture",
        account_id="paper-test",
        account_equity=Decimal("100000"),
        positions=(PositionSnapshot(symbol="AAPL", quantity=0, reference_price=Decimal("10")),),
    )

    with pytest.raises(DataValidationError, match="missing expected-universe"):
        approve_dry_run(plan, incomplete, settings, bootstrap=True)


def test_non_session_and_wrong_decision_clock_are_rejected(tmp_path, bars) -> None:
    settings = Settings(db_path=tmp_path / "ledger-v2.sqlite3")
    sunday = date(2026, 1, 4)
    with pytest.raises(DataValidationError, match="not an XNYS session"):
        make_plan(
            bars,
            settings,
            market_date=sunday,
            decision_ts=datetime(2026, 1, 4, 14, 30, tzinfo=timezone.utc),
            execution_after=datetime(2026, 1, 4, 14, 30, tzinfo=timezone.utc),
            bars=bars[bars["session"] <= "2026-01-02"],
        )

    correct = default_decision_timestamp(date(2026, 1, 6))
    with pytest.raises(DataValidationError, match="decision_ts"):
        make_plan(
            bars,
            settings,
            decision_ts=correct + timedelta(minutes=1),
            execution_after=correct + timedelta(minutes=1),
        )


def test_factor_snapshot_rejects_future_availability() -> None:
    with pytest.raises(ValueError, match="available_at"):
        FactorSnapshot(
            strategy_id="x",
            symbol="AAPL",
            market_date=date(2026, 1, 6),
            decision_ts=datetime(2026, 1, 6, 14, 30, tzinfo=timezone.utc),
            available_at=datetime(2026, 1, 6, 14, 31, tzinfo=timezone.utc),
            data_version="fixture",
            values=(FactorValue(name="score", value=Decimal("1")),),
        )
