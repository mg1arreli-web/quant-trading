from __future__ import annotations

import sys

from quant_trading import cli


def test_cli_dry_run_records_plan_without_submitting(monkeypatch, tmp_path, bars, capsys) -> None:
    csv_path = tmp_path / "bars.csv"
    bars[bars["session"] <= "2026-01-05"].to_csv(csv_path, index=False)
    db_path = tmp_path / "ledger.sqlite3"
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
            "--prices",
            "10",
            "10",
            "--account-equity",
            "100000",
        ],
    )

    assert cli.main() == 0
    output = capsys.readouterr().out
    assert "client_order_ids" in output
    assert "approved" in output


def test_parse_utc_preserves_an_explicit_offset() -> None:
    assert cli._parse_utc("2026-01-06T09:30:00-05:00").isoformat() == "2026-01-06T14:30:00+00:00"


def test_cli_plan_reads_versioned_catalog_and_records_non_executable_plan(monkeypatch, tmp_path, bars, capsys) -> None:
    from quant_trading.data.catalog import LocalDataCatalog

    data_path = tmp_path / "catalog"
    LocalDataCatalog(data_path).write_bars(
        bars[bars["session"] <= "2026-01-05"], dataset="fixture-bars", data_version="v1"
    )
    monkeypatch.setenv("QUANT_DATA_PATH", str(data_path))
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "ledger.sqlite3"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "quant",
            "plan",
            "--dataset",
            "fixture-bars",
            "--data-version",
            "v1",
            "--market-date",
            "2026-01-06",
        ],
    )

    assert cli.main() == 0
    output = capsys.readouterr().out
    assert "equal-weight" in output
    assert "approved" in output
