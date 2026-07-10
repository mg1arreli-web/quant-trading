"""NYSE session helpers. All storage timestamps remain UTC; session logic is explicit."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import cast

import exchange_calendars as xcals

NYSE = xcals.get_calendar("XNYS")


def previous_session(session: date) -> date:
    """Return the previous actual NYSE session for a market date."""
    return cast(date, NYSE.previous_session(session).date())


def is_session(session: date) -> bool:
    """Return whether a date is an NYSE session."""
    return bool(NYSE.is_session(session))


def session_open(session: date) -> datetime:
    """Return the calendar-provided UTC open for an actual NYSE session."""
    if not is_session(session):
        raise ValueError(f"{session} is not an XNYS session")
    opened = cast(datetime, NYSE.session_open(session).to_pydatetime())
    return opened.astimezone(timezone.utc)


def sessions_in_range(start: date, end: date) -> tuple[date, ...]:
    """Return every actual NYSE session from ``start`` through ``end``."""
    if end < start:
        raise ValueError("session range end cannot precede start")
    return tuple(cast(date, session.date()) for session in NYSE.sessions_in_range(start, end))
