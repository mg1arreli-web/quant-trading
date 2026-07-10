"""Read Alpaca historical daily bars into the V1.1 provenance schema.

This adapter has market-data read capability only. It imports no trading client
and has no order-submission method.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

import pandas as pd
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

from ..errors import DataValidationError
from .catalog import CatalogEntry, LocalDataCatalog
from .validation import validate_bars

NEW_YORK = ZoneInfo("America/New_York")


class StockBarsClient(Protocol):
    """Narrow protocol used to keep tests independent of the real Alpaca client."""

    def get_stock_bars(self, request_params: StockBarsRequest) -> object: ...


@dataclass(frozen=True)
class AlpacaDailyBarsReader:
    """Historical daily-bar reader pinned to the IEX/ALL-adjustment provenance policy."""

    client: StockBarsClient
    feed: DataFeed = DataFeed.IEX
    adjustment: Adjustment = Adjustment.ALL

    @classmethod
    def from_env(cls) -> "AlpacaDailyBarsReader":
        api_key = os.getenv("ALPACA_API_KEY")
        api_secret = os.getenv("ALPACA_API_SECRET")
        if not api_key or not api_secret:
            raise DataValidationError("ALPACA_API_KEY and ALPACA_API_SECRET are required for market-data ingestion")
        return cls(StockHistoricalDataClient(api_key=api_key, secret_key=api_secret))

    def fetch_daily_bars(self, symbols: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        """Fetch daily IEX bars and assign a conservative end-of-session availability time."""
        if not symbols:
            raise DataValidationError("at least one symbol is required")
        if start.tzinfo is None or end.tzinfo is None:
            raise DataValidationError("start and end must be timezone-aware")
        if start >= end:
            raise DataValidationError("start must be before end")
        request = StockBarsRequest(
            symbol_or_symbols=sorted(set(symbols)),
            start=start,
            end=end,
            timeframe=TimeFrame.Day,
            adjustment=self.adjustment,
            feed=self.feed,
        )
        result = self.client.get_stock_bars(request)
        frame = getattr(result, "df", None)
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            raise DataValidationError("Alpaca returned no daily bars")
        normalized = frame.reset_index().rename(columns={"timestamp": "bar_timestamp"})
        required = {"symbol", "bar_timestamp", "open", "close", "volume"}
        missing = required.difference(normalized.columns)
        if missing:
            raise DataValidationError(f"Alpaca bar response missing columns: {sorted(missing)}")
        timestamp = pd.to_datetime(normalized["bar_timestamp"], utc=True)
        session_local = timestamp.dt.tz_convert(NEW_YORK).dt.date
        normalized["session"] = pd.to_datetime(session_local, utc=True)
        # A daily close is made available only after its entire session. The policy
        # is deliberately conservative and is stored in the data-version string.
        normalized["available_at"] = normalized["session"] + pd.Timedelta(hours=23, minutes=59)
        output = normalized[["session", "symbol", "open", "close", "volume", "available_at"]].copy()
        return validate_bars(output, required_symbols=set(symbols))

    def ingest(
        self,
        catalog: LocalDataCatalog,
        *,
        symbols: list[str],
        start: datetime,
        end: datetime,
        data_version: str,
    ) -> CatalogEntry:
        bars = self.fetch_daily_bars(symbols, start, end)
        return catalog.write_bars(bars, dataset="alpaca_daily_iex_all_eod", data_version=data_version)
