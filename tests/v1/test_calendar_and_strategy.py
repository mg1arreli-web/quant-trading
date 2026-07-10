from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from quant_trading.calendar import is_session, previous_session
from quant_trading.errors import DataValidationError
from quant_trading.strategy.benchmarks import equal_weight, momentum_shadow_weights


def test_previous_session_skips_weekend() -> None:
    assert previous_session(date(2026, 1, 5)) == date(2026, 1, 2)
    assert is_session(date(2026, 1, 5)) is True
    assert is_session(date(2026, 1, 3)) is False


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
