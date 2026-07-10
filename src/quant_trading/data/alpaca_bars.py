"""Read Alpaca historical daily bars into the V1.2 provenance schema.

This adapter has market-data read capability only. It imports no trading client
and has no order-submission method.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

import pandas as pd
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

from ..errors import DataValidationError
from .catalog import CatalogEntry, CatalogProvenance, LocalDataCatalog, SourceRequest
from .validation import normalize_expected_symbols, validate_bars

NEW_YORK = ZoneInfo("America/New_York")
ALPACA_DAILY_DATASET = "alpaca_daily_iex_all_eod"
ALPACA_EXCHANGE_CALENDAR = "XNYS"
ALPACA_AVAILABILITY_POLICY = "daily_bar_available_at_23:59_utc_on_session_date"
ALPACA_SOURCE_POLICY = "alpaca_stock_bars_iex_only"


class StockBarsClient(Protocol):
    """Narrow protocol used to keep tests independent of the real Alpaca client."""

    def get_stock_bars(self, request_params: StockBarsRequest) -> object: ...


@dataclass(frozen=True)
class AlpacaDailyBarsReader:
    """Historical daily-bar reader pinned to the IEX/ALL-adjustment provenance policy."""

    client: StockBarsClient
    feed: DataFeed = DataFeed.IEX
    adjustment: Adjustment = Adjustment.ALL

    def __post_init__(self) -> None:
        if self.feed != DataFeed.IEX or self.adjustment != Adjustment.ALL:
            raise DataValidationError("V1.2 Alpaca ingestion is pinned to IEX feed with ALL adjustment")

    @classmethod
    def from_env(cls) -> "AlpacaDailyBarsReader":
        api_key = os.getenv("ALPACA_API_KEY")
        api_secret = os.getenv("ALPACA_API_SECRET")
        if not api_key or not api_secret:
            raise DataValidationError("ALPACA_API_KEY and ALPACA_API_SECRET are required for market-data ingestion")
        return cls(StockHistoricalDataClient(api_key=api_key, secret_key=api_secret))

    def fetch_daily_bars(self, symbols: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        """Fetch daily IEX bars and assign a conservative end-of-session availability time."""
        expected_symbols = normalize_expected_symbols(symbols)
        if start.tzinfo is None or end.tzinfo is None:
            raise DataValidationError("start and end must be timezone-aware")
        if start >= end:
            raise DataValidationError("start must be before end")
        request = StockBarsRequest(
            symbol_or_symbols=list(expected_symbols),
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
        return validate_bars(output, expected_symbols=expected_symbols)

    def ingest(
        self,
        catalog: LocalDataCatalog,
        *,
        symbols: list[str],
        start: datetime,
        end: datetime,
        data_version: str,
    ) -> CatalogEntry:
        expected_symbols = normalize_expected_symbols(symbols)
        bars = self.fetch_daily_bars(list(expected_symbols), start, end)
        provenance = CatalogProvenance(
            source_request=SourceRequest(
                source=ALPACA_SOURCE_POLICY,
                symbols=expected_symbols,
                start=start,
                end=end,
            ),
            feed=str(self.feed.value),
            adjustment=str(self.adjustment.value),
            retrieved_at=datetime.now(timezone.utc),
            exchange_calendar=ALPACA_EXCHANGE_CALENDAR,
            availability_policy=ALPACA_AVAILABILITY_POLICY,
        )
        return catalog.write_bars(
            bars,
            dataset=ALPACA_DAILY_DATASET,
            data_version=data_version,
            expected_symbols=expected_symbols,
            provenance=provenance,
        )
