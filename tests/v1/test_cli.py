from __future__ import annotations

import json
import sys
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from quant_trading import cli
from quant_trading.data.catalog import LocalDataCatalog
from quant_trading.domain import PortfolioSnapshot, PositionSnapshot
from quant_trading.errors import InsufficientHistoryError
from quant_trading.ledger import Ledger
from quant_trading.services import default_decision_timestamp
from quant_trading.strategy.v2 import universe_symbols


def test_cli_backtest_v2_uses_verified_catalog_and_fresh_ledger(monkeypatch, tmp_path, capsys) -> None:
    sessions = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
    rows = [
        {
            "session": session,
            "symbol": symbol,
            "open": 100.0,
            "close": 100.0,
            "volume": 1_000_000,
            "available_at": session + pd.Timedelta(hours=21),
        }
        for session in sessions
        for symbol in universe_symbols()
    ]
    data_path = tmp_path / "catalog"
    LocalDataCatalog(data_path).write_bars(
        pd.DataFrame(rows),
        dataset="v2-fixture",
        data_version="two-sessions",
        expected_symbols=universe_symbols(),
    )
    monkeypatch.setenv("QUANT_DATA_PATH", str(data_path))
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "fresh-ledger.sqlite3"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "quant",
            "backtest-v2",
            "--dataset",
            "v2-fixture",
            "--data-version",
            "two-sessions",
        ],
    )

    assert cli.main() == 0
    output = json.loads(capsys.readouterr().out)
    assert output["dataset"] == "v2-fixture"
    assert output["final_portfolio_value"] == 100_000.0
    assert output["strategy_id"] == "diversified-risk-v2.1"
    Ledger(tmp_path / "fresh-ledger.sqlite3").verify_integrity()


def test_cli_dry_run_records_atomic_bootstrap_bundle(monkeypatch, tmp_path, bars, capsys) -> None:
    csv_path = tmp_path / "bars.csv"
    historical = bars[bars["session"] <= "2026-01-05"]
    historical.to_csv(csv_path, index=False)
    snapshot_path = tmp_path / "portfolio.json"
    snapshot = PortfolioSnapshot(
        captured_at=default_decision_timestamp(date(2026, 1, 6)),
        source="fixture",
        account_id="paper-test",
        account_equity=Decimal("100000"),
        positions=(
            PositionSnapshot(symbol="AAPL", quantity=0, reference_price=Decimal("10")),
            PositionSnapshot(symbol="MSFT", quantity=0, reference_price=Decimal("10")),
        ),
    )
    snapshot_path.write_text(snapshot.model_dump_json(), encoding="utf-8")
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "ledger-v2.sqlite3"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "quant",
            "dry-run",
            "--bars",
            str(csv_path),
            "--market-date",
            "2026-01-06",
            "--symbols",
            "AAPL",
            "MSFT",
            "--portfolio-snapshot",
            str(snapshot_path),
            "--bootstrap",
        ],
    )

    assert cli.main() == 0
    output = capsys.readouterr().out
    assert '"allowed": true' in output
    assert '"client_order_ids"' in output
    assert '"turnover": "0.4"' in output


def test_parse_utc_preserves_an_explicit_offset() -> None:
    assert cli._parse_utc("2026-01-06T09:30:00-05:00").isoformat() == "2026-01-06T14:30:00+00:00"


def test_cli_plan_reads_verified_catalog_and_records_research_plan(monkeypatch, tmp_path, bars, capsys) -> None:
    from quant_trading.data.catalog import LocalDataCatalog

    data_path = tmp_path / "catalog"
    LocalDataCatalog(data_path).write_bars(
        bars[bars["session"] <= "2026-01-05"],
        dataset="fixture-bars",
        data_version="v2",
        expected_symbols=("AAPL", "MSFT"),
    )
    monkeypatch.setenv("QUANT_DATA_PATH", str(data_path))
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "ledger-v2.sqlite3"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "quant",
            "plan",
            "--dataset",
            "fixture-bars",
            "--data-version",
            "v2",
            "--market-date",
            "2026-01-06",
        ],
    )

    assert cli.main() == 0
    output = capsys.readouterr().out
    assert '"strategy_id":"equal-weight"' in output
    assert '"plan_id"' in output
    assert '"expected_symbols":["AAPL","MSFT"]' in output


def test_cli_rejects_removed_implicit_price_and_equity_flags(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "quant",
            "dry-run",
            "--bars",
            str(tmp_path / "bars.csv"),
            "--market-date",
            "2026-01-06",
            "--symbols",
            "AAPL",
            "--prices",
            "10",
            "--account-equity",
            "100000",
        ],
    )

    with pytest.raises(SystemExit):
        cli.main()


def test_cli_momentum_warmup_cannot_become_a_liquidation_dry_run(monkeypatch, tmp_path, bars) -> None:
    csv_path = tmp_path / "bars.csv"
    bars[bars["session"] <= "2026-01-05"].to_csv(csv_path, index=False)
    snapshot_path = tmp_path / "portfolio.json"
    snapshot = PortfolioSnapshot(
        captured_at=default_decision_timestamp(date(2026, 1, 6)),
        source="fixture",
        account_id="paper-test",
        account_equity=Decimal("100000"),
        positions=(
            PositionSnapshot(symbol="AAPL", quantity=100, reference_price=Decimal("10")),
            PositionSnapshot(symbol="MSFT", quantity=0, reference_price=Decimal("10")),
        ),
    )
    snapshot_path.write_text(snapshot.model_dump_json(), encoding="utf-8")
    db_path = tmp_path / "ledger-v2.sqlite3"
    monkeypatch.setenv("QUANT_DB_PATH", str(db_path))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "quant",
            "dry-run",
            "--bars",
            str(csv_path),
            "--market-date",
            "2026-01-06",
            "--symbols",
            "AAPL",
            "MSFT",
            "--portfolio-snapshot",
            str(snapshot_path),
            "--strategy",
            "momentum",
        ],
    )

    with pytest.raises(InsufficientHistoryError):
        cli.main()
    assert Ledger(db_path).approvals() == []


@pytest.mark.parametrize("command", ["plan", "dry-run"])
def test_v2_strategy_is_rejected_by_plan_and_dry_run(monkeypatch, command) -> None:
    monkeypatch.setattr(sys, "argv", ["quant", command, "--strategy", "diversified-risk-v2.1"])

    with pytest.raises(SystemExit):
        cli.main()
