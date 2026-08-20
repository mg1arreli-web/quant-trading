"""Bounded, read-only projections of evidence, catalogs, and research artifacts."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..config import Settings
from ..data.catalog import LocalDataCatalog
from ..ledger import REQUIRED_TABLES, SCHEMA_VERSION
from ..strategy.v2 import DiversifiedRiskSpec, universe_symbols

DEFAULT_V21_ARTIFACT = Path("data/strategy-v2-research-v2-1.json")
DEFAULT_V31_ARTIFACT = Path("data/strategy-v3-1-dynamic.json")


class EvidenceStateError(RuntimeError):
    """Raised when an existing evidence store cannot be trusted or interpreted."""


class _V31Model(BaseModel):
    model_config = ConfigDict(extra="allow")


class _V31Metric(_V31Model):
    label: str = Field(min_length=1)
    role: Literal["candidate", "benchmark", "scenario_control"]
    sessions: int = Field(gt=0)
    net_return: float
    cagr: float
    sharpe: float
    sortino: float
    max_drawdown: float
    qqq_correlation: float
    qqq_beta: float
    information_ratio_vs_qqq: float
    turnover: float = Field(ge=0)
    transaction_costs: float = Field(ge=0)


class _V31SelectionSnapshot(_V31Model):
    decision_session: str = Field(min_length=10)
    execution_session: str = Field(min_length=10)
    decision_cutoff: str = Field(min_length=10)
    effective_regime: Literal["risk_on", "neutral", "risk_off", "crisis"]
    candidate_count: int = Field(ge=0)
    eligible_count: int = Field(ge=0)
    selected_count: int = Field(ge=0)
    selection_shortfall: bool
    eligible_core_symbols: list[str]
    selected_core_symbols: list[str]
    transition_core_symbols: list[str]
    target_core_symbols: list[str]
    rejected_history: int = Field(ge=0)
    rejected_price: int = Field(ge=0)
    rejected_liquidity: int = Field(ge=0)
    rejected_membership: int = Field(ge=0)
    membership_uncovered: int = Field(ge=0)
    membership_mode: str = Field(min_length=1)
    availability_mode: str = Field(min_length=1)
    gross: float = Field(ge=0)
    gross_limit: float = Field(ge=0)
    turnover: float = Field(ge=0)
    turnover_limit: float = Field(ge=0)
    target_delta_turnover: float = Field(ge=0)
    target_delta_limit: float = Field(ge=0)
    forced_derisk_turnover: float = Field(ge=0)


class _V31Selection(_V31Model):
    latest: _V31SelectionSnapshot
    recent: list[_V31SelectionSnapshot] = Field(min_length=1)
    shortfall_decisions: int = Field(ge=0)
    hard_cap_breaches: int = Field(ge=0)


class _V31Synthetic(_V31Model):
    enabled: Literal[False]
    constructed_in_default_path: Literal[False]
    promotion_eligible: Literal[False]
    limitation: str = Field(min_length=1)


class _V31Universe(_V31Model):
    policy: str = Field(min_length=1)
    candidate_symbols: list[str] = Field(min_length=1)
    candidate_count: int = Field(gt=0)
    membership_mode: str = Field(min_length=1)
    membership_sha256: str | None
    survivorship_bias_removed: bool
    selection_rules: dict[str, float | int]


class _V31Gate(_V31Model):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    passed: bool
    detail: str = Field(min_length=1)


class _V31Readiness(_V31Model):
    status: Literal["research_only"]
    next_gate: str | None
    all_gates_passed: Literal[False]
    auto_promote: Literal[False]
    historical_result_eligible_for_promotion: Literal[False]
    gates: list[_V31Gate] = Field(min_length=5)


class _V31Audit(_V31Model):
    decision: str = Field(min_length=1)
    fixed_findings: list[str] = Field(min_length=1)
    open_limits: list[str]


class _V31Spec(_V31Model):
    top_n: int = Field(gt=0)
    buffer_keep: int = Field(gt=0)
    max_single_name: float = Field(gt=0, le=1)
    turnover_cap: float = Field(gt=0, le=2)
    rebalance_weekdays: list[int] | tuple[int, ...]
    monthly_cadence: bool
    regime_budgets: dict[str, tuple[float, float, float, float]]


class _V31Artifact(_V31Model):
    schema_version: Literal[2]
    generated_at_utc: str = Field(min_length=10)
    strategy_id: str = Field(min_length=1)
    research_status: Literal["research_challenger"]
    fingerprint: str = Field(min_length=16)
    catalog: str = Field(min_length=1)
    catalog_sha256: str = Field(min_length=64, max_length=64)
    universe_sha256: str = Field(min_length=64, max_length=64)
    code_hashes: dict[str, str]
    synthetic_put: _V31Synthetic
    universe: _V31Universe
    selection: _V31Selection
    update_readiness: _V31Readiness
    audit: _V31Audit
    spec: _V31Spec
    metrics: list[_V31Metric] = Field(min_length=3)

    @model_validator(mode="after")
    def validate_contract(self) -> _V31Artifact:
        labels = {metric.label for metric in self.metrics}
        if len(labels) != len(self.metrics) or "qqq-100" not in labels:
            raise ValueError("V3.1 artifact requires the qqq-100 comparator")
        if sum(metric.role == "candidate" for metric in self.metrics) != 1:
            raise ValueError("V3.1 artifact requires exactly one candidate metric")
        required_hashes = {
            "strategy_implementation_sha256",
            "research_runner_sha256",
            "backtest_engine_sha256",
        }
        if set(self.code_hashes) != required_hashes or any(len(value) != 64 for value in self.code_hashes.values()):
            raise ValueError("V3.1 artifact code hashes are incomplete")
        if self.universe.candidate_count != len(self.universe.candidate_symbols):
            raise ValueError("V3.1 candidate count does not match candidate symbols")
        if self.update_readiness.all_gates_passed != all(gate.passed for gate in self.update_readiness.gates):
            raise ValueError("V3.1 readiness summary does not match its gates")
        required_gates = {
            "data",
            "universe",
            "preregistration",
            "independent_anchor",
            "evaluation",
            "shadow",
        }
        if {gate.id for gate in self.update_readiness.gates} != required_gates:
            raise ValueError("V3.1 readiness gates are incomplete")
        anchor = next(gate for gate in self.update_readiness.gates if gate.id == "independent_anchor")
        if anchor.passed:
            raise ValueError("V3.1 local artifact cannot satisfy the independent anchor gate")
        return self


class EvidenceReader:
    """Read-only dashboard projection; never initializes or migrates evidence."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection | None]:
        path = self.settings.db_path.expanduser()
        if not path.exists():
            yield None
            return
        if path.is_symlink() or not path.is_file():
            raise EvidenceStateError("evidence ledger path is not a regular file")
        uri = f"{path.resolve().as_uri()}?mode=ro"
        try:
            connection = sqlite3.connect(uri, uri=True, timeout=5)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
        except sqlite3.Error as error:
            raise EvidenceStateError("evidence ledger cannot be opened read-only") from error
        try:
            self._verify_schema(connection)
            yield connection
        except sqlite3.Error as error:
            raise EvidenceStateError("evidence ledger query failed") from error
        finally:
            connection.close()

    @staticmethod
    def _verify_schema(connection: sqlite3.Connection) -> None:
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if not REQUIRED_TABLES.issubset(tables):
            raise EvidenceStateError("evidence ledger does not contain the required V2 tables")
        versions = [int(row[0]) for row in connection.execute("SELECT version FROM schema_meta")]
        if versions != [SCHEMA_VERSION]:
            raise EvidenceStateError("evidence ledger schema version is incompatible")

    @staticmethod
    def _count(connection: sqlite3.Connection, table: str, where: str = "") -> int:
        if table not in REQUIRED_TABLES:
            raise ValueError("unsupported evidence table")
        suffix = f" WHERE {where}" if where else ""
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}{suffix}").fetchone()[0])

    @staticmethod
    def _payloads(
        connection: sqlite3.Connection,
        *,
        table: str,
        order_by: str,
        limit: int,
    ) -> list[dict[str, object]]:
        allowed = {
            "research_plans": "market_date DESC, strategy_id, plan_id",
            "approval_records": "rowid DESC",
            "dry_run_bundles": "rowid DESC",
            "run_attempts": "rowid DESC",
        }
        if allowed.get(table) != order_by:
            raise ValueError("unsupported evidence projection")
        safe_limit = min(max(limit, 1), 200)
        rows = connection.execute(
            f"SELECT payload FROM {table} ORDER BY {order_by} LIMIT ?",
            (safe_limit,),
        ).fetchall()
        return [json.loads(str(row["payload"])) for row in rows]

    def overview(self) -> dict[str, object]:
        empty_counts = {
            "plans": 0,
            "approvals": 0,
            "allowed_approvals": 0,
            "blocked_approvals": 0,
            "bundles": 0,
            "intents": 0,
            "run_attempts": 0,
        }
        with self._connection() as connection:
            if connection is None:
                return {
                    "ledger_state": "missing",
                    "ledger_path": str(self.settings.db_path),
                    "counts": empty_counts,
                    "recent_plans": [],
                    "recent_run_attempts": [],
                }
            counts = {
                "plans": self._count(connection, "research_plans"),
                "approvals": self._count(connection, "approval_records"),
                "allowed_approvals": self._count(connection, "approval_records", "allowed = 1"),
                "blocked_approvals": self._count(connection, "approval_records", "allowed = 0"),
                "bundles": self._count(connection, "dry_run_bundles"),
                "intents": self._count(connection, "order_intents"),
                "run_attempts": self._count(connection, "run_attempts"),
            }
            recent_plans = self._payloads(
                connection,
                table="research_plans",
                order_by="market_date DESC, strategy_id, plan_id",
                limit=8,
            )
            recent_run_attempts = self._payloads(
                connection,
                table="run_attempts",
                order_by="rowid DESC",
                limit=20,
            )
            return {
                "ledger_state": "ready",
                "ledger_path": str(self.settings.db_path),
                "counts": counts,
                "recent_plans": recent_plans,
                "recent_run_attempts": recent_run_attempts,
            }

    def list_payloads(self, table: str, *, limit: int = 50) -> list[dict[str, object]]:
        order_by = {
            "research_plans": "market_date DESC, strategy_id, plan_id",
            "approval_records": "rowid DESC",
            "dry_run_bundles": "rowid DESC",
            "run_attempts": "rowid DESC",
        }.get(table)
        if order_by is None:
            raise ValueError("unsupported evidence table")
        with self._connection() as connection:
            if connection is None:
                return []
            return self._payloads(connection, table=table, order_by=order_by, limit=limit)

    def catalog(self) -> dict[str, object]:
        catalog = LocalDataCatalog(self.settings.data_path)
        root = self.settings.data_path.expanduser()
        if not root.exists():
            return {"state": "missing", "data_path": str(root), "versions": []}
        versions: list[dict[str, object]] = []
        errors: list[str] = []
        for dataset_dir in sorted(path for path in root.iterdir() if path.is_dir() and not path.name.startswith(".")):
            if dataset_dir.name.endswith(".sqlite3") or dataset_dir.suffix == ".sqlite3":
                continue
            for version_dir in sorted(path for path in dataset_dir.iterdir() if path.is_dir()):
                try:
                    entry = catalog.read_manifest(dataset=dataset_dir.name, data_version=version_dir.name)
                except Exception as error:  # keep other versions visible
                    errors.append(f"{dataset_dir.name}/{version_dir.name}: {error}")
                    continue
                versions.append(
                    {
                        "dataset": entry.dataset,
                        "data_version": entry.data_version,
                        "symbols": list(entry.expected_symbols),
                        "symbol_count": len(entry.expected_symbols),
                        "first_session": entry.first_session.isoformat(),
                        "last_session": entry.last_session.isoformat(),
                        "rows": entry.row_count,
                        "canonical_sha256": entry.canonical_sha256,
                        "parquet_sha256": entry.parquet_sha256,
                    }
                )
        state = "ready" if versions else ("error" if errors else "empty")
        return {
            "state": state,
            "data_path": str(root),
            "versions": versions,
            "errors": errors,
            "frozen_universe": list(universe_symbols()),
        }


def load_strategy_v21_artifact(path: Path | None = None) -> dict[str, Any]:
    artifact_path = (path or DEFAULT_V21_ARTIFACT).expanduser()
    if not artifact_path.exists():
        raise FileNotFoundError(f"V2.1 research artifact not found: {artifact_path}")
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    digest = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    spec = DiversifiedRiskSpec()
    strategies = payload.get("strategies", {})
    candidate = strategies.get("diversified_risk_v2_1") or strategies.get("diversified_risk_v2")
    three_year = None
    if isinstance(candidate, dict):
        three_year = candidate.get("reporting_horizons", {}).get("three_years")
    return {
        "artifact_path": str(artifact_path),
        "artifact_sha256": digest,
        "strategy_id": spec.strategy_id,
        "rebalance_cadence": spec.rebalance_cadence,
        "promotion_assessment": payload.get("promotion_assessment", {}),
        "cadence_sensitivity": payload.get("cadence_sensitivity", {}),
        "historical_uncertainty": payload.get("historical_uncertainty", {}),
        "regime_decomposition": payload.get("regime_decomposition", {}),
        "catalog": payload.get("catalog", {}),
        "cost_model": payload.get("cost_model", {}),
        "hashes": {
            key: payload.get(key)
            for key in (
                "research_runner_sha256",
                "backtest_engine_sha256",
                "strategy_implementation_sha256",
                "benchmark_implementation_sha256",
                "universe_sha256",
            )
        },
        "strategy_names": sorted(strategies),
        "candidate_three_year": three_year,
        "strategies": strategies,
        "spec": {
            "strategy_id": spec.strategy_id,
            "rebalance_cadence": spec.rebalance_cadence,
            "use_trend": spec.use_trend,
            "use_inverse_volatility": spec.use_inverse_volatility,
            "use_risk_state": spec.use_risk_state,
            "max_gross_exposure": str(spec.max_gross_exposure),
            "max_single_name_weight": str(spec.max_single_name_weight),
            "risk_off_scale": str(spec.risk_off_scale),
            "sleeve_budgets": {name: str(value) for name, value in spec.sleeve_budgets},
        },
    }


def load_strategy_v31_artifact(path: Path | None = None) -> dict[str, Any]:
    """Load a complete no-put V3.1 dashboard artifact without recomputing research."""

    artifact_path = (path or DEFAULT_V31_ARTIFACT).expanduser()
    if not artifact_path.exists():
        raise FileNotFoundError(f"V3.1 research artifact not found: {artifact_path}")
    try:
        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        validated = _V31Artifact.model_validate(payload)
    except (json.JSONDecodeError, ValidationError) as error:
        raise EvidenceStateError("V3.1 artifact failed the complete dashboard contract") from error
    return {
        **validated.model_dump(mode="json"),
        "artifact_path": str(artifact_path),
        "artifact_sha256": hashlib.sha256(artifact_path.read_bytes()).hexdigest(),
    }


def list_research_artifacts(data_path: Path) -> list[dict[str, object]]:
    root = data_path.expanduser()
    if not root.exists():
        return []
    artifacts: list[dict[str, object]] = []
    for path in sorted(root.glob("strategy-v*.json")):
        raw = path.read_bytes()
        artifacts.append(
            {
                "name": path.name,
                "path": str(path),
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    return artifacts


def list_strategy_docs(docs_path: Path) -> list[dict[str, object]]:
    root = docs_path.expanduser()
    if not root.exists():
        return []
    docs: list[dict[str, object]] = []
    for path in sorted(root.glob("STRATEGY_V*.md")):
        docs.append(
            {
                "name": path.name,
                "path": str(path),
                "bytes": path.stat().st_size,
            }
        )
    return docs


def summarize_agent_loop(evidence_dir: Path) -> list[dict[str, object]]:
    root = evidence_dir.expanduser()
    if not root.exists():
        return []
    summaries: list[dict[str, object]] = []
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        events = payload.get("events", [])
        phase_counts: dict[str, int] = {}
        last_summary = None
        if isinstance(events, list):
            for event in events:
                if not isinstance(event, dict):
                    continue
                phase = str(event.get("phase", "unknown"))
                phase_counts[phase] = phase_counts.get(phase, 0) + 1
                last_summary = event.get("summary")
        summaries.append(
            {
                "name": path.name,
                "path": str(path),
                "created_at": payload.get("created_at"),
                "event_count": len(events) if isinstance(events, list) else 0,
                "phase_counts": phase_counts,
                "last_summary": last_summary,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    return summaries
