from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest
from alpaca.data.enums import Adjustment, DataFeed

from quant_trading.data.alpaca_bars import AlpacaDailyBarsReader
from quant_trading.errors import DataValidationError


class FakeBarSet:
    def __init__(self, frame: pd.DataFrame) -> None:
        self.df = frame


class FakeClient:
    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame
        self.request = None

    def get_stock_bars(self, request_params):
        self.request = request_params
        return FakeBarSet(self.frame)


def _bar_frame() -> pd.DataFrame:
    index = pd.MultiIndex.from_tuples(
        [
            ("AAPL", pd.Timestamp("2026-01-05 05:00:00+00:00")),
            ("MSFT", pd.Timestamp("2026-01-05 05:00:00+00:00")),
        ],
        names=["symbol", "timestamp"],
    )
    return pd.DataFrame({"open": [10.0, 20.0], "close": [11.0, 21.0], "volume": [100, 200]}, index=index)


def test_alpaca_reader_uses_iex_adjusted_daily_bars_and_conservative_availability() -> None:
    client = FakeClient(_bar_frame())
    reader = AlpacaDailyBarsReader(client)
    bars = reader.fetch_daily_bars(
        ["MSFT", "AAPL"],
        datetime(2026, 1, 1, tzinfo=timezone.utc),
        datetime(2026, 1, 7, tzinfo=timezone.utc),
    )

    assert client.request.feed is DataFeed.IEX
    assert client.request.adjustment is Adjustment.ALL
    assert bars["session"].iloc[0] == pd.Timestamp("2026-01-05", tz="UTC")
    assert bars["available_at"].iloc[0] == pd.Timestamp("2026-01-05 23:59:00", tz="UTC")


def test_alpaca_reader_requires_explicit_credentials(monkeypatch) -> None:
    monkeypatch.delenv("ALPACA_API_KEY", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET", raising=False)

    with pytest.raises(DataValidationError, match="required"):
        AlpacaDailyBarsReader.from_env()
