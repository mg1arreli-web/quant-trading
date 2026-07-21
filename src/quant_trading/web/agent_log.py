"""Append-only agent/Codex activity log for the LLM-driven research loop."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    metadata_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_events (
    event_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    role TEXT NOT NULL,
    event_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    artifact_paths_json TEXT NOT NULL,
    FOREIGN KEY(session_id) REFERENCES agent_sessions(session_id)
);
CREATE INDEX IF NOT EXISTS idx_agent_events_session_created
    ON agent_events(session_id, created_at DESC);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class AgentLogStore:
    """Local SQLite store for conversation/tool activity around research work."""

    def __init__(self, path: Path) -> None:
        self.path = path.expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            versions = [int(row[0]) for row in connection.execute("SELECT version FROM schema_meta")]
            if not versions:
                connection.execute("INSERT INTO schema_meta(version) VALUES (?)", (SCHEMA_VERSION,))
            elif versions != [SCHEMA_VERSION]:
                raise RuntimeError("agent log schema version is incompatible")

    def create_session(
        self,
        *,
        title: str,
        source: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        session_id = str(uuid.uuid4())
        started_at = _utc_now()
        payload = {
            "session_id": session_id,
            "title": title.strip(),
            "source": source,
            "status": "open",
            "started_at": started_at,
            "ended_at": None,
            "metadata": metadata or {},
        }
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_sessions(
                    session_id, title, source, status, started_at, ended_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    payload["session_id"],
                    payload["title"],
                    payload["source"],
                    payload["status"],
                    payload["started_at"],
                    json.dumps(payload["metadata"], sort_keys=True),
                ),
            )
            connection.execute(
                """
                INSERT INTO agent_events(
                    event_id, session_id, created_at, role, event_type, summary, detail_json, artifact_paths_json
                ) VALUES (?, ?, ?, 'system', 'session_opened', ?, '{}', '[]')
                """,
                (str(uuid.uuid4()), session_id, started_at, f"Opened session: {payload['title']}"),
            )
        return payload

    def list_sessions(self, *, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = min(max(limit, 1), 200)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT session_id, title, source, status, started_at, ended_at, metadata_json,
                       (SELECT COUNT(*) FROM agent_events e WHERE e.session_id = s.session_id) AS event_count
                FROM agent_sessions s
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [
            {
                "session_id": row["session_id"],
                "title": row["title"],
                "source": row["source"],
                "status": row["status"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "metadata": json.loads(row["metadata_json"]),
                "event_count": int(row["event_count"]),
            }
            for row in rows
        ]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT session_id, title, source, status, started_at, ended_at, metadata_json
                FROM agent_sessions WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "session_id": row["session_id"],
            "title": row["title"],
            "source": row["source"],
            "status": row["status"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
            "metadata": json.loads(row["metadata_json"]),
        }

    def list_events(self, session_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        if self.get_session(session_id) is None:
            raise KeyError(session_id)
        safe_limit = min(max(limit, 1), 500)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT event_id, session_id, created_at, role, event_type, summary, detail_json, artifact_paths_json
                FROM agent_events
                WHERE session_id = ?
                ORDER BY created_at DESC, event_id DESC
                LIMIT ?
                """,
                (session_id, safe_limit),
            ).fetchall()
        return [
            {
                "event_id": row["event_id"],
                "session_id": row["session_id"],
                "created_at": row["created_at"],
                "role": row["role"],
                "event_type": row["event_type"],
                "summary": row["summary"],
                "detail": json.loads(row["detail_json"]),
                "artifact_paths": json.loads(row["artifact_paths_json"]),
            }
            for row in rows
        ]

    def append_event(
        self,
        session_id: str,
        *,
        role: str,
        event_type: str,
        summary: str,
        detail: dict[str, Any] | None = None,
        artifact_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError(session_id)
        if session["status"] != "open":
            raise RuntimeError("cannot append events to a closed agent session")
        event = {
            "event_id": str(uuid.uuid4()),
            "session_id": session_id,
            "created_at": _utc_now(),
            "role": role,
            "event_type": event_type.strip(),
            "summary": summary.strip(),
            "detail": detail or {},
            "artifact_paths": list(artifact_paths or []),
        }
        # Refuse absolute secret-looking env dumps in detail keys.
        forbidden = {"api_key", "api_secret", "password", "token", "master_key", "authorization"}
        lowered = {str(key).lower() for key in event["detail"]}
        if forbidden.intersection(lowered):
            raise ValueError("agent event detail contains forbidden secret-like keys")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_events(
                    event_id, session_id, created_at, role, event_type, summary, detail_json, artifact_paths_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event["event_id"],
                    event["session_id"],
                    event["created_at"],
                    event["role"],
                    event["event_type"],
                    event["summary"],
                    json.dumps(event["detail"], sort_keys=True),
                    json.dumps(event["artifact_paths"], sort_keys=True),
                ),
            )
        return event

    def close_session(self, session_id: str, *, status: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError(session_id)
        if session["status"] != "open":
            return session
        ended_at = _utc_now()
        with self._connect() as connection:
            connection.execute(
                "UPDATE agent_sessions SET status = ?, ended_at = ? WHERE session_id = ?",
                (status, ended_at, session_id),
            )
            connection.execute(
                """
                INSERT INTO agent_events(
                    event_id, session_id, created_at, role, event_type, summary, detail_json, artifact_paths_json
                ) VALUES (?, ?, ?, 'system', 'session_closed', ?, ?, '[]')
                """,
                (
                    str(uuid.uuid4()),
                    session_id,
                    ended_at,
                    f"Closed session with status={status}",
                    json.dumps({"status": status}, sort_keys=True),
                ),
            )
        updated = self.get_session(session_id)
        assert updated is not None
        return updated
