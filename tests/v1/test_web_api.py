from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from quant_trading.config import Settings
from quant_trading.web.app import create_app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    settings = Settings(db_path=tmp_path / "missing-ledger.sqlite3", data_path=tmp_path / "data")
    settings.data_path.mkdir(parents=True, exist_ok=True)
    # Minimal V2.1 artifact for dashboard reads.
    artifact = settings.data_path / "strategy-v2-research-v2-1.json"
    artifact.write_text(
        json.dumps(
            {
                "strategies": {
                    "diversified_risk_v2_1": {
                        "strategy_fingerprint": "abc",
                        "decision_diagnostics": {"rebalances": 1},
                        "reporting_horizons": {
                            "three_years": {
                                "total_return": 0.1,
                                "annualized_sharpe": 1.0,
                                "maximum_drawdown": -0.05,
                                "total_turnover": 1.2,
                                "modeled_transaction_costs": 10.0,
                                "average_gross_exposure": 0.5,
                                "sessions": 100,
                                "per_sleeve_return_contribution": {"growth": 0.05},
                            }
                        },
                    }
                },
                "promotion_assessment": {
                    "ready_for_forward_shadow": True,
                    "promote_beyond_research": False,
                },
                "cadence_sensitivity": {},
                "historical_uncertainty": {},
                "regime_decomposition": {},
                "catalog": {},
                "cost_model": {},
                "research_runner_sha256": "a" * 64,
                "backtest_engine_sha256": "b" * 64,
                "strategy_implementation_sha256": "c" * 64,
                "benchmark_implementation_sha256": "d" * 64,
                "universe_sha256": "e" * 64,
            }
        ),
        encoding="utf-8",
    )
    app = create_app(
        settings,
        agent_log_path=tmp_path / "agent-control.sqlite3",
        research_artifact=artifact,
    )
    return TestClient(app)


def test_health_and_overview(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["strategy_id"] == "diversified-risk-v2.1"
    assert body["order_submission_enabled"] is False

    overview = client.get("/api/overview")
    assert overview.status_code == 200
    payload = overview.json()
    assert payload["strategy_state"] == "ready"
    assert payload["strategy_summary"]["strategy_id"] == "diversified-risk-v2.1"
    assert payload["evidence"]["ledger_state"] == "missing"


def test_strategy_v21_detail(client: TestClient) -> None:
    response = client.get("/api/strategy/v2_1")
    assert response.status_code == 200
    payload = response.json()
    assert "diversified_risk_v2_1" in payload["strategies"]
    path = client.get("/api/strategy/v2_1/paths/diversified_risk_v2_1")
    assert path.status_code == 200
    assert path.json()["name"] == "diversified_risk_v2_1"


def test_agent_session_logging(client: TestClient) -> None:
    created = client.put(
        "/api/agent/sessions",
        json={"title": "Codex debug", "source": "codex", "metadata": {"task": "v2.1"}},
    )
    assert created.status_code == 200
    session_id = created.json()["session_id"]

    listed = client.get("/api/agent/sessions")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    event = client.put(
        f"/api/agent/sessions/{session_id}/events",
        json={
            "role": "assistant",
            "event_type": "command",
            "summary": "Reproduced V2.1 research replay",
            "detail": {"command": "run_strategy_v2_research.py"},
            "artifact_paths": ["data/strategy-v2-research-v2-1.json"],
        },
    )
    assert event.status_code == 200

    forbidden = client.put(
        f"/api/agent/sessions/{session_id}/events",
        json={
            "role": "assistant",
            "event_type": "secret",
            "summary": "bad",
            "detail": {"api_key": "should-not-store"},
        },
    )
    assert forbidden.status_code == 400

    detail = client.get(f"/api/agent/sessions/{session_id}")
    assert detail.status_code == 200
    assert len(detail.json()["events"]) >= 2

    closed = client.put(f"/api/agent/sessions/{session_id}/close", json={"status": "completed"})
    assert closed.status_code == 200
    assert closed.json()["status"] == "completed"


def test_loopback_health_ok(client: TestClient) -> None:
    blocked = client.get("/api/health")
    assert blocked.status_code == 200


def test_safety_endpoint(client: TestClient) -> None:
    response = client.get("/api/safety")
    assert response.status_code == 200
    assert response.json()["order_submission_enabled"] is False


def test_artifacts_and_catalog_and_missing_strategy(tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "missing.sqlite3", data_path=tmp_path / "data")
    settings.data_path.mkdir(parents=True, exist_ok=True)
    app = create_app(settings, agent_log_path=tmp_path / "agent.sqlite3", research_artifact=tmp_path / "missing.json")
    client = TestClient(app)
    assert client.get("/api/strategy/v2_1").status_code == 404
    catalog = client.get("/api/catalog").json()
    assert catalog["state"] in {"empty", "missing", "ready", "error"}
    artifacts = client.get("/api/artifacts").json()
    assert "research_artifacts" in artifacts
    assert client.get("/api/evidence/run_attempts").status_code == 200
    assert client.get("/api/evidence/not_a_table").status_code == 404
    assert client.get("/api/agent/loop-evidence").status_code == 200


def test_evidence_reader_helpers(tmp_path: Path) -> None:
    from quant_trading.web.evidence import (
        list_research_artifacts,
        list_strategy_docs,
        summarize_agent_loop,
    )

    data = tmp_path / "data"
    data.mkdir()
    artifact = data / "strategy-v2-research-demo.json"
    artifact.write_text("{}", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "STRATEGY_V2_1_DEMO.md").write_text("# demo\n", encoding="utf-8")
    loop = tmp_path / ".agent-loop"
    loop.mkdir()
    (loop / "evidence.json").write_text(
        json.dumps({"created_at": "2026-07-21", "events": [{"phase": "validation", "summary": "ok"}]}),
        encoding="utf-8",
    )
    assert list_research_artifacts(data)
    assert list_strategy_docs(docs)
    assert summarize_agent_loop(loop)[0]["event_count"] == 1


def test_evidence_ledger_ready(tmp_path: Path) -> None:
    import sqlite3

    from quant_trading.ledger import SCHEMA_TABLE_SQL, SCHEMA_VERSION
    from quant_trading.web.evidence import EvidenceReader

    db_path = tmp_path / "ledger.sqlite3"
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA foreign_keys=OFF")
    for sql in SCHEMA_TABLE_SQL.values():
        connection.execute(sql)
    connection.execute("INSERT INTO schema_meta(version) VALUES (?)", (SCHEMA_VERSION,))
    connection.execute(
        "INSERT INTO run_attempts(attempt_id, command, outcome, payload) VALUES (?, ?, ?, ?)",
        ("a1", "backtest-v2", "ok", json.dumps({"command": "backtest-v2", "status": "ok"})),
    )
    connection.execute(
        "INSERT INTO research_plans(plan_id, strategy_id, market_date, payload) VALUES (?, ?, ?, ?)",
        ("p1", "demo", "2026-07-21", json.dumps({"plan_id": "p1", "strategy_id": "demo"})),
    )
    connection.execute(
        "INSERT INTO portfolio_snapshots(snapshot_id, payload) VALUES (?, ?)",
        ("s1", json.dumps({"snapshot_id": "s1"})),
    )
    connection.execute(
        "INSERT INTO approval_records(approval_id, plan_id, snapshot_id, allowed, payload) VALUES (?, ?, ?, 1, ?)",
        ("ap1", "p1", "s1", json.dumps({"allowed": True})),
    )
    connection.execute(
        """
        INSERT INTO dry_run_bundles(bundle_id, plan_id, approval_id, snapshot_id, payload)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("b1", "p1", "ap1", "s1", json.dumps({"bundle_id": "b1"})),
    )
    connection.execute(
        """
        INSERT INTO order_intents(
            client_order_id, bundle_id, approval_id, plan_id, snapshot_id, symbol, payload
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ("i1", "b1", "ap1", "p1", "s1", "AAPL", json.dumps({"symbol": "AAPL"})),
    )
    connection.commit()
    connection.close()

    settings = Settings(db_path=db_path, data_path=tmp_path / "data")
    settings.data_path.mkdir(exist_ok=True)
    overview = EvidenceReader(settings).overview()
    assert overview["ledger_state"] == "ready"
    assert overview["counts"]["run_attempts"] == 1
    assert overview["counts"]["plans"] == 1
    assert EvidenceReader(settings).list_payloads("run_attempts")


def test_agent_unknown_session_and_closed_append(tmp_path: Path) -> None:
    from quant_trading.web.agent_log import AgentLogStore

    store = AgentLogStore(tmp_path / "agent.sqlite3")
    session = store.create_session(title="x", source="cli")
    store.close_session(session["session_id"], status="failed")
    with pytest.raises(KeyError):
        store.list_events("missing")
    with pytest.raises(RuntimeError):
        store.append_event(session["session_id"], role="assistant", event_type="x", summary="nope")


def test_agent_log_cli_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import sys

    from quant_trading import cli

    monkeypatch.setenv("QUANT_DATA_PATH", str(tmp_path / "data"))
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "ledger.sqlite3"))
    (tmp_path / "data").mkdir()

    monkeypatch.setattr(sys, "argv", ["quant", "agent-log", "open", "--title", "CLI session", "--source", "cli"])
    assert cli.main() == 0
    opened = json.loads(capsys.readouterr().out)
    session_id = opened["session_id"]

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "quant",
            "agent-log",
            "append",
            "--session-id",
            session_id,
            "--event-type",
            "note",
            "--summary",
            "hello from cli",
            "--detail",
            '{"ok": true}',
        ],
    )
    assert cli.main() == 0
    capsys.readouterr()

    monkeypatch.setattr(sys, "argv", ["quant", "agent-log", "list-sessions", "--limit", "10"])
    assert cli.main() == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["sessions"]

    monkeypatch.setattr(sys, "argv", ["quant", "agent-log", "show", "--session-id", session_id])
    assert cli.main() == 0
    capsys.readouterr()

    monkeypatch.setattr(
        sys,
        "argv",
        ["quant", "agent-log", "close", "--session-id", session_id, "--status", "completed"],
    )
    assert cli.main() == 0
    closed = json.loads(capsys.readouterr().out)
    assert closed["status"] == "completed"


def test_mutation_origin_and_content_type_guards(client: TestClient) -> None:
    blocked_origin = client.put(
        "/api/agent/sessions",
        json={"title": "x", "source": "codex"},
        headers={"Origin": "https://evil.example"},
    )
    assert blocked_origin.status_code == 403

    bad_content = client.put(
        "/api/agent/sessions",
        content=b"title=x",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert bad_content.status_code == 415


def test_static_index_when_built() -> None:
    from quant_trading.web.app import STATIC_DIR, create_app

    if not (STATIC_DIR / "index.html").exists():
        pytest.skip("frontend static assets not built")
    app = create_app(Settings(db_path=Path("data/missing.sqlite3"), data_path=Path("data")))
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
