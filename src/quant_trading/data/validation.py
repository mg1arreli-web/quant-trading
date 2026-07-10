"""Strict market-data validation, canonicalization, and as-of filtering."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection
from datetime import datetime
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd

from ..errors import DataValidationError, FutureDataError

BAR_COLUMNS = ("session", "symbol", "open", "close", "volume", "available_at")
REQUIRED_BAR_COLUMNS = frozenset(BAR_COLUMNS)
CANONICAL_BAR_SCHEMA_VERSION = 1


def _normalize_symbol(value: object) -> str:
    if not isinstance(value, str):
        raise DataValidationError("bar symbols must be strings")
    symbol = value.strip().upper()
    if not symbol or any(character.isspace() for character in symbol):
        raise DataValidationError("bar symbols must be non-empty and contain no whitespace")
    return symbol


def normalize_expected_symbols(symbols: Collection[str]) -> tuple[str, ...]:
    """Return a deterministic, non-empty expected universe."""
    if isinstance(symbols, str):
        raise DataValidationError("expected_symbols must be a collection of symbols")
    normalized = tuple(sorted(_normalize_symbol(symbol) for symbol in symbols))
    if not normalized:
        raise DataValidationError("expected_symbols cannot be empty")
    if len(normalized) != len(set(normalized)):
        raise DataValidationError("expected_symbols must be unique")
    return normalized


def validate_bars(
    bars: pd.DataFrame,
    required_symbols: Collection[str] | None = None,
    *,
    expected_symbols: Collection[str] | None = None,
) -> pd.DataFrame:
    """Validate and normalize daily bars before safety-core use.

    ``required_symbols`` retains the legacy subset check. ``expected_symbols`` is
    the V1.2 fixed-universe contract and therefore rejects both absent and
    unexpected symbols.
    """
    if required_symbols is not None and expected_symbols is not None:
        raise DataValidationError("pass required_symbols or expected_symbols, not both")
    if bars.columns.duplicated().any():
        raise DataValidationError("bars contain duplicate columns")
    missing = REQUIRED_BAR_COLUMNS.difference(bars.columns)
    if missing:
        raise DataValidationError(f"bars missing columns: {sorted(missing)}")
    if bars.empty:
        raise DataValidationError("bars are empty")

    checked = bars.copy()
    try:
        checked["session"] = pd.to_datetime(checked["session"], utc=True, errors="raise").dt.normalize()
        checked["available_at"] = pd.to_datetime(checked["available_at"], utc=True, errors="raise")
    except (TypeError, ValueError) as error:
        raise DataValidationError("bars contain invalid session or availability timestamps") from error
    if checked[["session", "available_at"]].isna().any().any():
        raise DataValidationError("bars contain missing session or availability timestamps")

    checked["symbol"] = checked["symbol"].map(_normalize_symbol)
    for column in ("open", "close", "volume"):
        checked[column] = pd.to_numeric(checked[column], errors="coerce")
    numeric_values = checked[["open", "close", "volume"]]
    if numeric_values.isna().any().any() or not np.isfinite(numeric_values.to_numpy(dtype=float)).all():
        raise DataValidationError("bars contain non-finite or non-numeric prices or volume")
    if (checked[["open", "close"]] <= 0).any().any():
        raise DataValidationError("bars contain non-positive prices")
    if (checked["volume"] < 0).any():
        raise DataValidationError("bars contain negative volume")
    if (checked["available_at"] < checked["session"]).any():
        raise DataValidationError("bars contain availability timestamps before their session")
    if checked.duplicated(["session", "symbol"]).any():
        raise DataValidationError("bars contain duplicate session/symbol rows")

    found = set(checked["symbol"])
    if expected_symbols is not None:
        expected = set(normalize_expected_symbols(expected_symbols))
        absent = expected.difference(found)
        unexpected = found.difference(expected)
        if absent:
            raise DataValidationError(f"bars missing expected symbols: {sorted(absent)}")
        if unexpected:
            raise DataValidationError(f"bars contain unexpected symbols: {sorted(unexpected)}")
    elif required_symbols:
        required = set(normalize_expected_symbols(required_symbols))
        absent = required.difference(found)
        if absent:
            raise DataValidationError(f"bars missing required symbols: {sorted(absent)}")
    return checked.sort_values(["session", "symbol"], kind="stable").reset_index(drop=True)


def _canonical_number(value: object) -> str:
    number = Decimal(str(value))
    if number == 0:
        return "0"
    return format(number.normalize(), "f")


def _canonical_session(value: Any) -> str:
    return pd.Timestamp(value).date().isoformat()


def _canonical_timestamp(value: Any) -> str:
    return str(pd.Timestamp(value).value)


def canonical_bars_bytes(bars: pd.DataFrame) -> bytes:
    """Serialize the supported bar schema independently of row order and dtypes."""
    checked = validate_bars(bars)
    unexpected = set(checked.columns).difference(REQUIRED_BAR_COLUMNS)
    if unexpected:
        raise DataValidationError(f"bars contain unsupported columns: {sorted(unexpected)}")
    rows = []
    for session, symbol, open_price, close_price, volume, available_at in checked.loc[
        :, BAR_COLUMNS
    ].itertuples(index=False, name=None):
        rows.append(
            [
                _canonical_session(session),
                symbol,
                _canonical_number(open_price),
                _canonical_number(close_price),
                _canonical_number(volume),
                _canonical_timestamp(available_at),
            ]
        )
    payload = {
        "columns": BAR_COLUMNS,
        "rows": rows,
        "schema_version": CANONICAL_BAR_SCHEMA_VERSION,
    }
    return json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")


def canonical_bars_sha256(bars: pd.DataFrame) -> str:
    """Return the canonical SHA-256 for validated daily bars."""
    return hashlib.sha256(canonical_bars_bytes(bars)).hexdigest()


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


def require_latest_session_complete(
    bars: pd.DataFrame,
    required_symbols: Collection[str] | None = None,
    *,
    expected_symbols: Collection[str] | None = None,
) -> pd.DataFrame:
    """Ensure the most recent signal session contains the explicit universe."""
    if required_symbols is not None and expected_symbols is not None:
        raise DataValidationError("pass required_symbols or expected_symbols, not both")
    if expected_symbols is not None:
        expected = set(normalize_expected_symbols(expected_symbols))
        checked = validate_bars(bars, expected_symbols=expected)
    elif required_symbols:
        expected = set(normalize_expected_symbols(required_symbols))
        checked = validate_bars(bars, required_symbols=expected)
    else:
        expected = set()
        checked = validate_bars(bars)
    latest_session = checked["session"].max()
    latest_symbols = set(checked.loc[checked["session"] == latest_session, "symbol"])
    absent = expected.difference(latest_symbols)
    if absent:
        raise DataValidationError(
            f"latest session {_canonical_session(latest_session)} missing expected symbols: {sorted(absent)}"
        )
    return checked


def require_all_sessions_complete(bars: pd.DataFrame, *, expected_symbols: Collection[str]) -> pd.DataFrame:
    """Reject any observed session whose cross-section differs from the fixed universe."""
    expected = set(normalize_expected_symbols(expected_symbols))
    checked = validate_bars(bars, expected_symbols=expected)
    incomplete: list[str] = []
    for session, session_bars in checked.groupby("session", sort=True):
        found = set(session_bars["symbol"])
        if found != expected:
            missing = sorted(expected.difference(found))
            unexpected = sorted(found.difference(expected))
            incomplete.append(f"{_canonical_session(session)} missing={missing} unexpected={unexpected}")
    if incomplete:
        raise DataValidationError(f"bars contain incomplete sessions: {incomplete[:3]}")
    return checked
