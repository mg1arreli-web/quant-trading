"""A compact append-only SQLite ledger with run leases and idempotent entities."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import UUID

from .domain import ExecutionPlan, FactorSnapshot, OrderIntent, RiskEvent
from .errors import DuplicateRunError

SCHEMA_VERSION = 1


class Ledger:
    """Local transactional ledger for V1.1 dry-run evidence."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    version INTEGER NOT NULL
                )
                """
            )
            exists = connection.execute("SELECT COUNT(*) FROM schema_meta").fetchone()[0]
            if not exists:
                connection.execute("INSERT INTO schema_meta(version) VALUES (?)", (SCHEMA_VERSION,))
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_runs (
                    job_type TEXT NOT NULL,
                    market_date TEXT NOT NULL,
                    state TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    PRIMARY KEY (job_type, market_date)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS factor_snapshots (
                    strategy_id TEXT NOT NULL,
                    market_date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    data_version TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY(strategy_id, market_date, symbol, data_version)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS execution_plans (
                    plan_id TEXT PRIMARY KEY,
                    strategy_id TEXT NOT NULL,
                    market_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    UNIQUE(strategy_id, market_date)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS risk_events (
                    plan_id TEXT NOT NULL,
                    rule_name TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY(plan_id, rule_name),
                    FOREIGN KEY(plan_id) REFERENCES execution_plans(plan_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS order_intents (
                    client_order_id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    UNIQUE(plan_id, symbol),
                    FOREIGN KEY(plan_id) REFERENCES execution_plans(plan_id)
                )
                """
            )

    def acquire_lease(self, job_type: str, market_date: date) -> None:
        with self._connection() as connection:
            try:
                connection.execute(
                    "INSERT INTO job_runs(job_type, market_date, state, started_at) VALUES (?, ?, ?, ?)",
                    (job_type, market_date.isoformat(), "running", datetime.now(timezone.utc).isoformat()),
                )
            except sqlite3.IntegrityError as error:
                raise DuplicateRunError(f"{job_type} already leased for {market_date}") from error

    def record_factor_snapshot(self, snapshot: FactorSnapshot) -> None:
        """Persist an immutable factor snapshot or reject conflicting replay data."""
        payload = json.dumps(snapshot.model_dump(mode="json"), sort_keys=True)
        with self._connection() as connection:
            existing = connection.execute(
                """
                SELECT payload FROM factor_snapshots
                WHERE strategy_id = ? AND market_date = ? AND symbol = ? AND data_version = ?
                """,
                (
                    snapshot.strategy_id,
                    snapshot.market_date.isoformat(),
                    snapshot.symbol,
                    snapshot.data_version,
                ),
            ).fetchone()
            if existing is not None:
                if existing["payload"] != payload:
                    raise ValueError("a different factor snapshot already exists for this strategy/session/symbol")
                return
            connection.execute(
                """
                INSERT INTO factor_snapshots(strategy_id, market_date, symbol, data_version, payload)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    snapshot.strategy_id,
                    snapshot.market_date.isoformat(),
                    snapshot.symbol,
                    snapshot.data_version,
                    payload,
                ),
            )

    def record_plan(self, plan: ExecutionPlan) -> None:
        payload = json.dumps(plan.model_dump(mode="json"), sort_keys=True)
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT plan_id, payload FROM execution_plans WHERE strategy_id = ? AND market_date = ?",
                (plan.strategy_id, plan.market_date.isoformat()),
            ).fetchone()
            if existing is not None:
                if existing["payload"] != payload:
                    raise ValueError("a different plan already exists for this strategy and market date")
                return
            connection.execute(
                """
                INSERT INTO execution_plans(plan_id, strategy_id, market_date, status, payload)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    str(plan.plan_id),
                    plan.strategy_id,
                    plan.market_date.isoformat(),
                    plan.status,
                    payload,
                ),
            )
            for event in plan.risk_events:
                self._record_risk_event(connection, plan.plan_id, event)

    def _record_risk_event(self, connection: sqlite3.Connection, plan_id: UUID, event: RiskEvent) -> None:
        connection.execute(
            "INSERT OR IGNORE INTO risk_events(plan_id, rule_name, severity, payload) VALUES (?, ?, ?, ?)",
            (str(plan_id), event.rule_name, event.severity, json.dumps(event.model_dump(mode="json"), sort_keys=True)),
        )

    def record_order_intent(self, intent: OrderIntent) -> None:
        payload = json.dumps(intent.model_dump(mode="json"), sort_keys=True)
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT payload FROM order_intents WHERE client_order_id = ?", (intent.client_order_id,)
            ).fetchone()
            if existing is not None:
                if existing["payload"] != payload:
                    raise ValueError("a different order intent already exists for this client_order_id")
                return
            connection.execute(
                "INSERT INTO order_intents(client_order_id, plan_id, symbol, payload) VALUES (?, ?, ?, ?)",
                (intent.client_order_id, str(intent.plan_id), intent.symbol, payload),
            )

    def has_order_intent(self, client_order_id: str) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM order_intents WHERE client_order_id = ?", (client_order_id,)
            ).fetchone()
        return row is not None

    def plans(self) -> list[dict[str, object]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT payload FROM execution_plans ORDER BY market_date, strategy_id"
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]
