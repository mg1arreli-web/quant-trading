from __future__ import annotations

from datetime import timedelta

import pytest

from quant_trading.data.validation import validate_bars, visible_as_of
from quant_trading.errors import FutureDataError


def test_visible_as_of_rejects_future_data(bars, decision_ts) -> None:
    future = bars.copy()
    future.loc[future.index[0], "available_at"] = decision_ts + timedelta(seconds=1)

    with pytest.raises(FutureDataError):
        visible_as_of(future, decision_ts)


def test_validate_bars_rejects_duplicate_session_symbol(bars) -> None:
    duplicated = bars.copy()
    duplicated.loc[len(duplicated)] = duplicated.iloc[0]

    with pytest.raises(Exception, match="duplicate"):
        validate_bars(duplicated)


def test_latest_session_requires_all_target_symbols(bars) -> None:
    from quant_trading.data.validation import require_latest_session_complete

    missing_latest = bars[~((bars["session"] == "2026-01-06") & (bars["symbol"] == "MSFT"))]
    with pytest.raises(Exception, match="latest session"):
        require_latest_session_complete(missing_latest, {"AAPL", "MSFT"})
