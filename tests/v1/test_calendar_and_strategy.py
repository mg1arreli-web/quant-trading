from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pandas as pd
import pytest

from quant_trading.calendar import is_session, previous_session, session_open, sessions_in_range
from quant_trading.errors import DataValidationError
from quant_trading.strategy.benchmarks import equal_weight, momentum_shadow_weights


def test_previous_session_skips_weekend() -> None:
    assert previous_session(date(2026, 1, 5)) == date(2026, 1, 2)
    assert is_session(date(2026, 1, 5)) is True
    assert is_session(date(2026, 1, 3)) is False


def test_session_open_is_calendar_provided_utc_and_dst_aware() -> None:
    assert session_open(date(2026, 1, 5)) == datetime(2026, 1, 5, 14, 30, tzinfo=timezone.utc)
    assert session_open(date(2026, 3, 9)) == datetime(2026, 3, 9, 13, 30, tzinfo=timezone.utc)


def test_sessions_in_range_excludes_weekends_and_xnys_holidays() -> None:
    assert sessions_in_range(date(2026, 7, 2), date(2026, 7, 6)) == (
        date(2026, 7, 2),
        date(2026, 7, 6),
    )


def test_sessions_in_range_rejects_reverse_dates() -> None:
    with pytest.raises(ValueError, match="cannot precede"):
        sessions_in_range(date(2026, 1, 6), date(2026, 1, 5))


def test_session_open_rejects_non_session() -> None:
    with pytest.raises(ValueError, match="not an XNYS session"):
        session_open(date(2026, 7, 3))


def test_equal_weight_sorts_and_preserves_gross() -> None:
    weights = equal_weight(["MSFT", "AAPL"], Decimal("0.60"))
    assert list(weights) == ["AAPL", "MSFT"]
    assert sum(weights.values()) == Decimal("0.60")


def test_empty_equal_weight_universe_is_rejected() -> None:
    with pytest.raises(DataValidationError):
        equal_weight([], Decimal("0.60"))


def test_momentum_shadow_weights_choose_positive_relative_momentum() -> None:
    history = pd.DataFrame(
        {
            "session": pd.date_range("2026-01-01", periods=4, tz="UTC").repeat(2),
            "symbol": ["AAPL", "MSFT"] * 4,
            "close": [10, 10, 11, 9, 12, 8, 13, 7],
        }
    )
    weights = momentum_shadow_weights(history, lookback=3, gross_exposure=Decimal("0.60"))
    assert weights == {"AAPL": Decimal("0.60")}


def test_momentum_requires_sufficient_history() -> None:
    history = pd.DataFrame({"session": [pd.Timestamp("2026-01-01", tz="UTC")], "symbol": ["AAPL"], "close": [10]})
    with pytest.raises(DataValidationError, match="insufficient"):
        momentum_shadow_weights(history, lookback=2, gross_exposure=Decimal("0.60"))


def test_momentum_shadow_applies_optional_per_name_cap() -> None:
    history = pd.DataFrame(
        {
            "session": pd.date_range("2026-01-01", periods=4, tz="UTC").repeat(2),
            "symbol": ["AAPL", "MSFT"] * 4,
            "close": [10, 10, 11, 9, 12, 8, 13, 7],
        }
    )
    weights = momentum_shadow_weights(
        history,
        lookback=3,
        gross_exposure=Decimal("0.60"),
        max_single_name_weight=Decimal("0.20"),
    )

    assert weights == {"AAPL": Decimal("0.20")}


def test_momentum_rejects_incomplete_fixed_universe_window() -> None:
    history = pd.DataFrame(
        {
            "session": [
                pd.Timestamp("2026-01-01", tz="UTC"),
                pd.Timestamp("2026-01-01", tz="UTC"),
                pd.Timestamp("2026-01-02", tz="UTC"),
                pd.Timestamp("2026-01-03", tz="UTC"),
                pd.Timestamp("2026-01-03", tz="UTC"),
            ],
            "symbol": ["AAPL", "MSFT", "AAPL", "AAPL", "MSFT"],
            "close": [10, 10, 11, 12, 9],
        }
    )

    with pytest.raises(DataValidationError, match="complete fixed-universe"):
        momentum_shadow_weights(history, lookback=2, gross_exposure=Decimal("0.60"))
