from __future__ import annotations

from scripts.generate_backtest_evidence import render_markdown


def test_evidence_report_binds_fixture_lock_and_metrics(tmp_path) -> None:
    bars_path = tmp_path / "bars.csv"
    bars_path.write_text(
        "session,symbol,open,close,volume,available_at\n"
        "2026-01-02,AAPL,10,10,100,2026-01-02T21:00:00Z\n"
        "2026-01-02,MSFT,10,10,100,2026-01-02T21:00:00Z\n"
        "2026-01-05,AAPL,10,11,100,2026-01-05T21:00:00Z\n"
        "2026-01-05,MSFT,10,9,100,2026-01-05T21:00:00Z\n",
        encoding="utf-8",
    )

    report = render_markdown(bars_path, ("MSFT", "AAPL"))

    assert "CSV byte SHA-256" in report
    assert "canonical logical-bar SHA-256" in report
    assert "lockfile SHA-256" in report
    assert "settings fingerprint" in report
    assert "| Equal weight | 1 |" in report
