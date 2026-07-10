"""NYSE session helpers. All storage timestamps remain UTC; session logic is explicit."""

from __future__ import annotations

from datetime import date
from typing import cast

import exchange_calendars as xcals

NYSE = xcals.get_calendar("XNYS")


def previous_session(session: date) -> date:
    """Return the previous actual NYSE session for a market date."""
    return cast(date, NYSE.previous_session(session).date())


def is_session(session: date) -> bool:
    """Return whether a date is an NYSE session."""
    return bool(NYSE.is_session(session))
