from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest


@pytest.fixture
def decision_ts() -> datetime:
    return datetime(2026, 1, 6, 13, 30, tzinfo=timezone.utc)


@pytest.fixture
def bars() -> pd.DataFrame:
    """Three sessions designed to detect a same-day look-ahead leak."""
    rows = []
    sessions = ["2026-01-02", "2026-01-05", "2026-01-06"]
    closes = {
        "AAPL": [10.0, 5.0, 100.0],
        "MSFT": [10.0, 20.0, 1.0],
    }
    for session_idx, session in enumerate(sessions):
        available_at = pd.Timestamp(session, tz="UTC") + pd.Timedelta(hours=21)
        for symbol, values in closes.items():
            rows.append(
                {
                    "session": session,
                    "symbol": symbol,
                    "open": 10.0,
                    "close": values[session_idx],
                    "volume": 1_000_000,
                    "available_at": available_at,
                }
            )
    return pd.DataFrame(rows)
