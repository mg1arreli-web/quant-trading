"""SQLite V2 evidence ledger with per-connection integrity and atomic bundles."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from uuid import UUID

from pydantic import BaseModel

from .config import Settings
from .domain import DryRunBundle, FactorSnapshot, OrderIntent, ResearchPlan, RiskEvent, RunAttempt
from .errors import DataValidationError, SafetyViolation
from .execution.alpaca import AlpacaDryRunAdapter
from .identity import canonical_json

SCHEMA_VERSION = 2
REQUIRED_TABLES = {
    "schema_meta",
    "research_plans",
    "factor_snapshots",
    "plan_risk_events",
    "portfolio_snapshots",
    "approval_records",
    "approval_risk_events",
    "dry_run_bundles",
    "order_intents",
    "run_attempts",
}

SCHEMA_TABLE_SQL = {
    "schema_meta": """
        CREATE TABLE schema_meta (
            version INTEGER PRIMARY KEY CHECK (version = 2)
        )
    """,
    "research_plans": """
        CREATE TABLE research_plans (
            plan_id TEXT PRIMARY KEY,
            strategy_id TEXT NOT NULL,
            market_date TEXT NOT NULL,
            payload TEXT NOT NULL
        )
    """,
    "factor_snapshots": """
        CREATE TABLE factor_snapshots (
            plan_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(plan_id, symbol),
            FOREIGN KEY(plan_id) REFERENCES research_plans(plan_id)
        )
    """,
    "plan_risk_events": """
        CREATE TABLE plan_risk_events (
            plan_id TEXT NOT NULL,
            rule_name TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(plan_id, rule_name),
            FOREIGN KEY(plan_id) REFERENCES research_plans(plan_id)
        )
    """,
    "portfolio_snapshots": """
        CREATE TABLE portfolio_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL
        )
    """,
    "approval_records": """
        CREATE TABLE approval_records (
            approval_id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            snapshot_id TEXT NOT NULL,
            allowed INTEGER NOT NULL CHECK (allowed IN (0, 1)),
            payload TEXT NOT NULL,
            UNIQUE(approval_id, plan_id, snapshot_id),
            FOREIGN KEY(plan_id) REFERENCES research_plans(plan_id),
            FOREIGN KEY(snapshot_id) REFERENCES portfolio_snapshots(snapshot_id)
        )
    """,
    "approval_risk_events": """
        CREATE TABLE approval_risk_events (
            approval_id TEXT NOT NULL,
            rule_name TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(approval_id, rule_name),
            FOREIGN KEY(approval_id) REFERENCES approval_records(approval_id)
        )
    """,
    "dry_run_bundles": """
        CREATE TABLE dry_run_bundles (
            bundle_id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            approval_id TEXT NOT NULL UNIQUE,
            snapshot_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            UNIQUE(bundle_id, approval_id, plan_id, snapshot_id),
            FOREIGN KEY(plan_id) REFERENCES research_plans(plan_id),
            FOREIGN KEY(snapshot_id) REFERENCES portfolio_snapshots(snapshot_id),
            FOREIGN KEY(approval_id, plan_id, snapshot_id)
                REFERENCES approval_records(approval_id, plan_id, snapshot_id)
        )
    """,
    "order_intents": """
        CREATE TABLE order_intents (
            client_order_id TEXT PRIMARY KEY,
            bundle_id TEXT NOT NULL,
            approval_id TEXT NOT NULL,
            plan_id TEXT NOT NULL,
            snapshot_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            payload TEXT NOT NULL,
            UNIQUE(approval_id, symbol),
            FOREIGN KEY(bundle_id, approval_id, plan_id, snapshot_id)
                REFERENCES dry_run_bundles(bundle_id, approval_id, plan_id, snapshot_id)
        )
    """,
    "run_attempts": """
        CREATE TABLE run_attempts (
            attempt_id TEXT PRIMARY KEY,
            command TEXT NOT NULL,
            outcome TEXT NOT NULL,
            payload TEXT NOT NULL
        )
    """,
}


def _normalized_sql(value: str) -> str:
    return " ".join(value.split()).casefold()


def _payload(model: BaseModel) -> str:
    return canonical_json(model)


class Ledger:
    """Transactional evidence store for V1.2 research and dry-run artifacts."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def _connection(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA synchronous = FULL")
        journal_mode = str(connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]).casefold()
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            connection.close()
            raise DataValidationError("SQLite foreign-key enforcement could not be enabled")
        if journal_mode != "wal":
            connection.close()
            raise DataValidationError("SQLite WAL journal mode could not be enabled")
        try:
            if immediate:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            tables = {
                row["name"]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }
            if "schema_meta" in tables:
                versions = [row["version"] for row in connection.execute("SELECT version FROM schema_meta").fetchall()]
                if versions != [SCHEMA_VERSION]:
                    raise DataValidationError(
                        f"ledger schema {versions!r} is incompatible with V2; use a new ledger-v2 path"
                    )
                missing_tables = REQUIRED_TABLES.difference(tables)
                if missing_tables:
                    raise DataValidationError(f"V2 evidence ledger is missing tables: {sorted(missing_tables)}")
                self._verify_schema(connection)
                return
            if tables:
                raise DataValidationError("existing SQLite file is not a recognized V2 evidence ledger")
            script = ";\n".join(statement.strip() for statement in SCHEMA_TABLE_SQL.values())
            connection.executescript(f"{script};\nINSERT INTO schema_meta(version) VALUES (2);")
            self._verify_schema(connection)

    @staticmethod
    def _verify_schema(connection: sqlite3.Connection) -> None:
        rows = connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        actual = {str(row["name"]): str(row["sql"]) for row in rows}
        if set(actual) != REQUIRED_TABLES:
            raise DataValidationError("V2 evidence ledger table set does not match the required schema")
        for table, expected_sql in SCHEMA_TABLE_SQL.items():
            if _normalized_sql(actual[table]) != _normalized_sql(expected_sql):
                raise DataValidationError(f"V2 evidence ledger table {table!r} has an incompatible schema")

    @staticmethod
    def _insert_immutable(
        connection: sqlite3.Connection,
        *,
        table: str,
        key_column: str,
        key: str,
        payload: str,
        insert_sql: str,
        values: tuple[object, ...],
        conflict_message: str,
    ) -> None:
        existing = connection.execute(
            f"SELECT payload FROM {table} WHERE {key_column} = ?", (key,)
        ).fetchone()
        if existing is not None:
            if existing["payload"] != payload:
                raise ValueError(conflict_message)
            return
        connection.execute(insert_sql, values)

    def _record_risk_events(
        self,
        connection: sqlite3.Connection,
        *,
        table: str,
        owner_column: str,
        owner_id: UUID,
        events: tuple[RiskEvent, ...],
    ) -> None:
        for event in events:
            payload = _payload(event)
            existing = connection.execute(
                f"SELECT payload FROM {table} WHERE {owner_column} = ? AND rule_name = ?",
                (str(owner_id), event.rule_name),
            ).fetchone()
            if existing is not None:
                if existing["payload"] != payload:
                    raise ValueError("conflicting risk-event payload")
                continue
            connection.execute(
                f"INSERT INTO {table}({owner_column}, rule_name, payload) VALUES (?, ?, ?)",
                (str(owner_id), event.rule_name, payload),
            )

    def _record_plan(
        self,
        connection: sqlite3.Connection,
        plan: ResearchPlan,
        factor_snapshots: tuple[FactorSnapshot, ...],
    ) -> None:
        self._insert_immutable(
            connection,
            table="research_plans",
            key_column="plan_id",
            key=str(plan.plan_id),
            payload=_payload(plan),
            insert_sql=(
                "INSERT INTO research_plans(plan_id, strategy_id, market_date, payload) VALUES (?, ?, ?, ?)"
            ),
            values=(str(plan.plan_id), plan.strategy_id, plan.market_date.isoformat(), _payload(plan)),
            conflict_message="a different research plan already exists for this plan_id",
        )
        self._record_risk_events(
            connection,
            table="plan_risk_events",
            owner_column="plan_id",
            owner_id=plan.plan_id,
            events=plan.risk_events,
        )
        for snapshot in factor_snapshots:
            if (
                snapshot.strategy_id != plan.strategy_id
                or snapshot.market_date != plan.market_date
                or snapshot.data_version != plan.data_version
            ):
                raise ValueError("factor snapshot lineage does not match research plan")
            payload = _payload(snapshot)
            existing = connection.execute(
                "SELECT payload FROM factor_snapshots WHERE plan_id = ? AND symbol = ?",
                (str(plan.plan_id), snapshot.symbol),
            ).fetchone()
            if existing is not None:
                if existing["payload"] != payload:
                    raise ValueError("a different factor snapshot already exists for this plan/symbol")
                continue
            connection.execute(
                "INSERT INTO factor_snapshots(plan_id, symbol, payload) VALUES (?, ?, ?)",
                (str(plan.plan_id), snapshot.symbol, payload),
            )

    def record_research_plan(
        self, plan: ResearchPlan, factor_snapshots: tuple[FactorSnapshot, ...] = ()
    ) -> None:
        plan = ResearchPlan.model_validate(plan.model_dump(mode="python"))
        factor_snapshots = tuple(
            FactorSnapshot.model_validate(snapshot.model_dump(mode="python")) for snapshot in factor_snapshots
        )
        with self._connection(immediate=True) as connection:
            self._record_plan(connection, plan, factor_snapshots)

    def record_dry_run_bundle(self, bundle: DryRunBundle, settings: Settings) -> None:
        """Persist a complete dry-run evidence bundle in one immediate transaction."""
        bundle = DryRunBundle.model_validate(bundle.model_dump(mode="python"))
        adapter = AlpacaDryRunAdapter(settings)
        adapter.verify_approval(bundle.plan, bundle.portfolio_snapshot, bundle.approval)
        expected_intents = (
            adapter.build_intents(bundle.plan, bundle.portfolio_snapshot, bundle.approval)
            if bundle.approval.allowed
            else ()
        )
        if bundle.intents != expected_intents:
            raise SafetyViolation("dry-run bundle intents do not match the revalidated approval")
        with self._connection(immediate=True) as connection:
            self._record_plan(connection, bundle.plan, bundle.factor_snapshots)
            snapshot_id = bundle.portfolio_snapshot.fingerprint()
            self._insert_immutable(
                connection,
                table="portfolio_snapshots",
                key_column="snapshot_id",
                key=snapshot_id,
                payload=_payload(bundle.portfolio_snapshot),
                insert_sql="INSERT INTO portfolio_snapshots(snapshot_id, payload) VALUES (?, ?)",
                values=(snapshot_id, _payload(bundle.portfolio_snapshot)),
                conflict_message="a different portfolio snapshot already exists for this snapshot_id",
            )
            approval = bundle.approval
            self._insert_immutable(
                connection,
                table="approval_records",
                key_column="approval_id",
                key=str(approval.approval_id),
                payload=_payload(approval),
                insert_sql=(
                    "INSERT INTO approval_records(approval_id, plan_id, snapshot_id, allowed, payload) "
                    "VALUES (?, ?, ?, ?, ?)"
                ),
                values=(
                    str(approval.approval_id),
                    str(bundle.plan.plan_id),
                    snapshot_id,
                    int(approval.allowed),
                    _payload(approval),
                ),
                conflict_message="a different approval already exists for this approval_id",
            )
            self._record_risk_events(
                connection,
                table="approval_risk_events",
                owner_column="approval_id",
                owner_id=approval.approval_id,
                events=approval.events,
            )
            self._insert_immutable(
                connection,
                table="dry_run_bundles",
                key_column="bundle_id",
                key=str(bundle.bundle_id),
                payload=_payload(bundle),
                insert_sql=(
                    "INSERT INTO dry_run_bundles(bundle_id, plan_id, approval_id, snapshot_id, payload) "
                    "VALUES (?, ?, ?, ?, ?)"
                ),
                values=(
                    str(bundle.bundle_id),
                    str(bundle.plan.plan_id),
                    str(approval.approval_id),
                    snapshot_id,
                    _payload(bundle),
                ),
                conflict_message="a different dry-run bundle already exists for this bundle_id",
            )
            for intent in bundle.intents:
                self._insert_immutable(
                    connection,
                    table="order_intents",
                    key_column="client_order_id",
                    key=intent.client_order_id,
                    payload=_payload(intent),
                    insert_sql=(
                        "INSERT INTO order_intents(client_order_id, bundle_id, approval_id, plan_id, snapshot_id, "
                        "symbol, payload) VALUES (?, ?, ?, ?, ?, ?, ?)"
                    ),
                    values=(
                        intent.client_order_id,
                        str(bundle.bundle_id),
                        str(intent.approval_id),
                        str(intent.plan_id),
                        intent.portfolio_snapshot_id,
                        intent.symbol,
                        _payload(intent),
                    ),
                    conflict_message="a different order intent already exists for this client_order_id",
                )

    def record_order_intent(self, _: OrderIntent) -> None:
        raise SafetyViolation("order intents may only be persisted as part of an atomic dry-run bundle")

    def record_run_attempt(self, attempt: RunAttempt) -> None:
        with self._connection(immediate=True) as connection:
            self._insert_immutable(
                connection,
                table="run_attempts",
                key_column="attempt_id",
                key=str(attempt.attempt_id),
                payload=_payload(attempt),
                insert_sql="INSERT INTO run_attempts(attempt_id, command, outcome, payload) VALUES (?, ?, ?, ?)",
                values=(str(attempt.attempt_id), attempt.command, attempt.outcome, _payload(attempt)),
                conflict_message="a different run attempt already exists for this attempt_id",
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
                "SELECT payload FROM research_plans ORDER BY market_date, strategy_id, plan_id"
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def approvals(self) -> list[dict[str, object]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT payload FROM approval_records ORDER BY approval_id").fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def verify_integrity(self) -> None:
        with self._connection() as connection:
            self._verify_schema(connection)
            integrity = connection.execute("PRAGMA integrity_check").fetchall()
            foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
        if [row[0] for row in integrity] != ["ok"]:
            raise DataValidationError(f"SQLite integrity check failed: {integrity}")
        if foreign_keys:
            raise DataValidationError(f"SQLite foreign-key check failed: {foreign_keys}")
