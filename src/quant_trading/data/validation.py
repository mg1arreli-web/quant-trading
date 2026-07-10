"""Strict market-data validation and as-of filtering."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from ..errors import DataValidationError, FutureDataError

REQUIRED_BAR_COLUMNS = {"session", "symbol", "open", "close", "volume", "available_at"}


def validate_bars(bars: pd.DataFrame, required_symbols: set[str] | None = None) -> pd.DataFrame:
    """Validate daily bars before they can be used by a signal or backtest."""
    missing = REQUIRED_BAR_COLUMNS.difference(bars.columns)
    if missing:
        raise DataValidationError(f"bars missing columns: {sorted(missing)}")
    if bars.empty:
        raise DataValidationError("bars are empty")
    checked = bars.copy()
    checked["session"] = pd.to_datetime(checked["session"], utc=True).dt.normalize()
    checked["available_at"] = pd.to_datetime(checked["available_at"], utc=True)
    for column in ("open", "close", "volume"):
        checked[column] = pd.to_numeric(checked[column], errors="coerce")
    if checked[["open", "close", "volume"]].isna().any().any():
        raise DataValidationError("bars contain non-numeric prices or volume")
    if (checked[["open", "close"]] <= 0).any().any():
        raise DataValidationError("bars contain non-positive prices")
    if (checked["volume"] < 0).any():
        raise DataValidationError("bars contain negative volume")
    if checked.duplicated(["session", "symbol"]).any():
        raise DataValidationError("bars contain duplicate session/symbol rows")
    if required_symbols:
        found = set(checked["symbol"])
        absent = required_symbols.difference(found)
        if absent:
            raise DataValidationError(f"bars missing required symbols: {sorted(absent)}")
    return checked.sort_values(["session", "symbol"]).reset_index(drop=True)


def visible_as_of(bars: pd.DataFrame, decision_ts: datetime) -> pd.DataFrame:
    """Return data available by a decision timestamp, raising on future rows.

    Returning a silent subset would make an incomplete data feed look valid. A future
    row therefore triggers an explicit error instead.
    """
    if decision_ts.tzinfo is None:
        raise DataValidationError("decision_ts must be timezone-aware")
    checked = validate_bars(bars)
    decision = pd.Timestamp(decision_ts).tz_convert("UTC")
    future = checked[checked["available_at"] > decision]
    if not future.empty:
        examples = future[["symbol", "session", "available_at"]].head(3).to_dict("records")
        raise FutureDataError(f"data unavailable at decision time: {examples}")
    return checked[checked["available_at"] <= decision].copy()


def require_latest_session_complete(bars: pd.DataFrame, required_symbols: set[str]) -> pd.DataFrame:
    """Ensure the most recent signal session has every required symbol."""
    checked = validate_bars(bars, required_symbols=required_symbols)
    latest_session = checked["session"].max()
    latest_symbols = set(checked.loc[checked["session"] == latest_session, "symbol"])
    absent = required_symbols.difference(latest_symbols)
    if absent:
        raise DataValidationError(f"latest session {latest_session.date()} missing required symbols: {sorted(absent)}")
    return checked
