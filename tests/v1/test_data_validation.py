from __future__ import annotations

from datetime import timedelta

import pytest

from quant_trading.data.validation import (
    canonical_bars_sha256,
    normalize_expected_symbols,
    require_all_sessions_complete,
    require_latest_session_complete,
    validate_bars,
    visible_as_of,
)
from quant_trading.errors import DataValidationError, FutureDataError


def test_visible_as_of_rejects_future_data(bars, decision_ts) -> None:
    future = bars.copy()
    future.loc[future.index[0], "available_at"] = decision_ts + timedelta(seconds=1)

    with pytest.raises(FutureDataError):
        visible_as_of(future, decision_ts)


def test_validate_bars_rejects_duplicate_session_symbol(bars) -> None:
    duplicated = bars.copy()
    duplicated.loc[len(duplicated)] = duplicated.iloc[0]

    with pytest.raises(DataValidationError, match="duplicate"):
        validate_bars(duplicated)


def test_validate_bars_enforces_exact_expected_universe(bars) -> None:
    only_aapl = bars[bars["symbol"] == "AAPL"]

    with pytest.raises(DataValidationError, match="missing expected symbols.*MSFT"):
        validate_bars(only_aapl, expected_symbols=("AAPL", "MSFT"))
    with pytest.raises(DataValidationError, match="unexpected symbols.*MSFT"):
        validate_bars(bars, expected_symbols=("AAPL",))


def test_latest_session_requires_manifest_universe_not_latest_rows(bars) -> None:
    missing_latest = bars[~((bars["session"] == "2026-01-06") & (bars["symbol"] == "MSFT"))]

    with pytest.raises(DataValidationError, match="latest session.*MSFT"):
        require_latest_session_complete(missing_latest, expected_symbols=("AAPL", "MSFT"))


def test_all_sessions_require_complete_cross_sections(bars) -> None:
    incomplete = bars[~((bars["session"] == "2026-01-05") & (bars["symbol"] == "MSFT"))]

    with pytest.raises(DataValidationError, match="incomplete sessions.*MSFT"):
        require_all_sessions_complete(incomplete, expected_symbols=("AAPL", "MSFT"))


def test_canonical_digest_ignores_row_order_and_numeric_dtypes(bars) -> None:
    reordered = bars.sample(frac=1, random_state=11).copy()
    reordered["open"] = reordered["open"].astype(str)
    reordered["volume"] = reordered["volume"].astype(float)

    assert canonical_bars_sha256(reordered) == canonical_bars_sha256(bars)


def test_expected_symbols_are_canonical_and_unique() -> None:
    assert normalize_expected_symbols(["msft", " AAPL "]) == ("AAPL", "MSFT")
    with pytest.raises(DataValidationError, match="unique"):
        normalize_expected_symbols(["AAPL", "aapl"])
