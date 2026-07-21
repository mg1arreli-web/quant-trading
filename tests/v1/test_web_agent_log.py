from __future__ import annotations

from pathlib import Path

import pytest

from quant_trading.web.agent_log import AgentLogStore


def test_agent_log_append_and_close(tmp_path: Path) -> None:
    store = AgentLogStore(tmp_path / "agent.sqlite3")
    session = store.create_session(title="Session", source="codex")
    event = store.append_event(
        session["session_id"],
        role="tool",
        event_type="test",
        summary="hello",
        detail={"ok": True},
    )
    assert event["summary"] == "hello"
    events = store.list_events(session["session_id"])
    assert len(events) >= 2
    closed = store.close_session(session["session_id"], status="completed")
    assert closed["status"] == "completed"
    with pytest.raises(RuntimeError):
        store.append_event(session["session_id"], role="assistant", event_type="x", summary="nope")
