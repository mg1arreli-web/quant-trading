from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_trading.config import Settings
from quant_trading.web.app import create_app
from quant_trading.web.trading import TradingSummaryError, _metrics_from_curve


def test_metrics_from_curve_range() -> None:
    index = pd.to_datetime(["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"], utc=True)
    curve = pd.DataFrame(
        {
            "portfolio_value": [100.0, 110.0, 105.0, 120.0],
            "gross_exposure": [0.5, 0.5, 0.5, 0.5],
            "turnover": [0.0, 0.1, 0.0, 0.2],
            "transaction_costs": [0.0, 1.0, 0.0, 2.0],
        },
        index=index,
    )
    metrics = _metrics_from_curve(curve, start=date(2026, 1, 5), end=date(2026, 1, 7))
    assert metrics["sessions"] == 3
    assert metrics["total_return"] == pytest.approx(0.2)
    assert metrics["total_turnover"] == pytest.approx(0.3)
    assert metrics["modeled_transaction_costs"] == pytest.approx(3.0)


def test_trading_summary_endpoint_without_catalog(tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "missing.sqlite3", data_path=tmp_path / "data")
    settings.data_path.mkdir()
    app = create_app(
        settings,
        agent_log_path=tmp_path / "agent.sqlite3",
        research_artifact=tmp_path / "missing-research.json",
    )
    client = TestClient(app)
    response = client.get("/api/trading/summary")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"]["live_trading_enabled"] is False
    assert payload["status"]["mode"] == "research_replay"
    assert payload["status"]["replay_state"] in {"unavailable", "ready"}
    if payload["status"]["replay_state"] == "unavailable":
        assert payload["metrics"] is None


def test_metrics_rejects_empty_range() -> None:
    index = pd.to_datetime(["2026-01-02"], utc=True)
    curve = pd.DataFrame(
        {
            "portfolio_value": [100.0],
            "gross_exposure": [0.5],
            "turnover": [0.0],
            "transaction_costs": [0.0],
        },
        index=index,
    )
    with pytest.raises(TradingSummaryError):
        _metrics_from_curve(curve, start=date(2025, 1, 1), end=date(2025, 1, 2))


def test_trading_summary_service_from_cache(tmp_path: Path) -> None:
    import json

    from quant_trading.web.trading import TradingSummaryService

    settings = Settings(db_path=tmp_path / "missing.sqlite3", data_path=tmp_path / "data")
    settings.data_path.mkdir()
    research = settings.data_path / "strategy-v2-research-v2-1.json"
    research.write_text(
        json.dumps(
            {
                "strategies": {
                    "diversified_risk_v2_1": {
                        "decision_diagnostics": {"rebalances": 2},
                        "reporting_horizons": {
                            "three_years": {
                                "total_return": 0.2,
                                "annualized_sharpe": 1.2,
                                "maximum_drawdown": -0.05,
                            }
                        },
                    }
                },
                "promotion_assessment": {"ready_for_forward_shadow": True, "promote_beyond_research": False},
                "historical_uncertainty": {},
                "research_runner_sha256": "a" * 64,
                "backtest_engine_sha256": "b" * 64,
                "strategy_implementation_sha256": "c" * 64,
                "benchmark_implementation_sha256": "d" * 64,
                "universe_sha256": "e" * 64,
                "cadence_sensitivity": {},
                "regime_decomposition": {},
                "catalog": {},
                "cost_model": {},
            }
        ),
        encoding="utf-8",
    )
    service = TradingSummaryService(
        settings,
        research_artifact=research,
        cache_dir=tmp_path / "cache",
    )
    key = service._cache_key()
    cache_path = tmp_path / "cache" / f"trading-summary-{key}.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "generated_at": "2026-07-21T00:00:00+00:00",
                "dataset": "alpaca_daily_iex_all_eod",
                "data_version": "demo",
                "catalog_canonical_sha256": "f" * 64,
                "initial_capital": "100000",
                "paths": {
                    "diversified_risk_v2_1": {
                        "fingerprint": "fp",
                        "curve": [
                            {
                                "session": "2026-01-02",
                                "portfolio_value": 100000,
                                "gross_exposure": 0.5,
                                "turnover": 0.0,
                                "transaction_costs": 0.0,
                            },
                            {
                                "session": "2026-01-05",
                                "portfolio_value": 101000,
                                "gross_exposure": 0.55,
                                "turnover": 0.1,
                                "transaction_costs": 5.0,
                            },
                            {
                                "session": "2026-01-06",
                                "portfolio_value": 102000,
                                "gross_exposure": 0.55,
                                "turnover": 0.0,
                                "transaction_costs": 0.0,
                            },
                        ],
                        "decisions": [
                            {
                                "execution_session": "2026-01-05",
                                "action": "rebalance",
                                "reason_codes": ["monthly_rebalance", "risk_on"],
                                "target_weights": {"AAPL": "0.10", "MSFT": "0.05"},
                                "target_gross": "0.15",
                            }
                        ],
                        "last_decision": {
                            "execution_session": "2026-01-06",
                            "action": "hold",
                            "reason_codes": ["scheduled_hold", "monthly_cadence"],
                            "target_weights": {},
                            "holdings": {"AAPL": "0.10", "MSFT": "0.05"},
                        },
                    },
                    "spy_60_monthly": {
                        "fingerprint": "spy",
                        "curve": [
                            {
                                "session": "2026-01-02",
                                "portfolio_value": 100000,
                                "gross_exposure": 0.6,
                                "turnover": 0.0,
                                "transaction_costs": 0.0,
                            },
                            {
                                "session": "2026-01-05",
                                "portfolio_value": 100500,
                                "gross_exposure": 0.6,
                                "turnover": 0.0,
                                "transaction_costs": 1.0,
                            },
                            {
                                "session": "2026-01-06",
                                "portfolio_value": 101000,
                                "gross_exposure": 0.6,
                                "turnover": 0.0,
                                "transaction_costs": 0.0,
                            },
                        ],
                        "decisions": [],
                        "last_decision": {
                            "execution_session": "2026-01-06",
                            "action": "hold",
                            "reason_codes": ["scheduled_hold", "monthly_cadence"],
                            "target_weights": {},
                            "holdings": {"SPY": "0.60"},
                        },
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    summary = service.summary(path_name="diversified_risk_v2_1", start="2026-01-05", end="2026-01-06")
    assert summary["status"]["live_trading_enabled"] is False
    assert summary["metrics"]["sessions"] == 2
    assert summary["series"]
    assert "spy_60_monthly" in summary["comparators"]
    assert summary["holdings"][0]["symbol"] == "AAPL"
    assert summary["decisions_in_range"]["rebalances"] == 1

    app = create_app(settings, agent_log_path=tmp_path / "agent.sqlite3", research_artifact=research)
    # inject same cache dir service
    app.state.trading = service
    client = TestClient(app)
    response = client.get("/api/trading/summary?path=diversified_risk_v2_1&start=2026-01-05&end=2026-01-06")
    assert response.status_code == 200
    assert response.json()["metrics"]["sessions"] == 2


def test_trading_summary_unknown_path_and_series_points(tmp_path: Path) -> None:
    import json

    from quant_trading.web.trading import TradingSummaryService, _series_points

    settings = Settings(db_path=tmp_path / "missing.sqlite3", data_path=tmp_path / "data")
    settings.data_path.mkdir()
    service = TradingSummaryService(settings, research_artifact=tmp_path / "nope.json", cache_dir=tmp_path / "cache")
    key = service._cache_key()
    cache_path = tmp_path / "cache" / f"trading-summary-{key}.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "generated_at": "2026-07-21T00:00:00+00:00",
                "dataset": "demo",
                "data_version": "demo",
                "catalog_canonical_sha256": "f" * 64,
                "initial_capital": "100000",
                "paths": {
                    "diversified_risk_v2_1": {
                        "fingerprint": "fp",
                        "curve": [
                            {
                                "session": "2026-01-02",
                                "portfolio_value": 100.0,
                                "gross_exposure": 0.5,
                                "turnover": 0.0,
                                "transaction_costs": 0.0,
                            },
                            {
                                "session": "2026-01-05",
                                "portfolio_value": 110.0,
                                "gross_exposure": 0.5,
                                "turnover": 0.1,
                                "transaction_costs": 1.0,
                            },
                        ],
                        "decisions": [],
                        "last_decision": {
                            "execution_session": "2026-01-05",
                            "action": "rebalance",
                            "reason_codes": ["monthly_rebalance", "risk_off"],
                            "target_weights": {},
                            "holdings": {},
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(TradingSummaryError, match="unknown path"):
        service.summary(path_name="missing_path")
    summary = service.summary(path_name="diversified_risk_v2_1")
    assert summary["status"]["research_state"] == "missing"
    assert summary["metrics"]["sessions"] == 2
    index = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
    curve = pd.DataFrame(
        {
            "portfolio_value": [100.0, 110.0],
            "gross_exposure": [0.5, 0.5],
            "turnover": [0.0, 0.1],
            "transaction_costs": [0.0, 1.0],
        },
        index=index,
    )
    points = _series_points(curve, start=date(2026, 1, 5), end=None)
    assert len(points) == 1
    assert points[0]["session"] == "2026-01-05"


def test_trading_summary_run_paths_with_mocks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from decimal import Decimal
    from types import SimpleNamespace

    import pandas as pd

    from quant_trading.research.backtest import StrategyDecision
    from quant_trading.web import trading as trading_module
    from quant_trading.web.trading import TradingSummaryService

    sessions = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
    curve = pd.DataFrame(
        {
            "portfolio_value": [100000.0, 101000.0],
            "gross_exposure": [0.5, 0.55],
            "turnover": [0.0, 0.1],
            "transaction_costs": [0.0, 2.0],
        },
        index=sessions,
    )
    decision = StrategyDecision.rebalance(
        {"AAPL": Decimal("0.1")},
        reason_codes=("monthly_rebalance", "risk_on"),
        strategy_fingerprint="fp",
    )

    class FakeBacktester:
        def __init__(self, **kwargs):
            del kwargs

        def run(self, bars, strategy, *, expected_symbols, expected_strategy_fingerprint):
            del bars, strategy, expected_symbols, expected_strategy_fingerprint
            return SimpleNamespace(
                equity_curve=curve,
                decisions_by_execution_session={sessions[1]: decision},
                weights_by_execution_session={sessions[1]: {"AAPL": Decimal("0.1")}},
            )

    class FakeCatalog:
        def __init__(self, root):
            self.root = root

        def read_verified_version(self, *, dataset, data_version):
            entry = SimpleNamespace(
                dataset=dataset,
                data_version=data_version,
                expected_symbols=trading_module.universe_symbols(),
                canonical_sha256="a" * 64,
            )
            bars = pd.DataFrame({"session": sessions, "symbol": ["SPY", "SPY"]})
            return entry, bars, b""

    monkeypatch.setattr(trading_module, "LocalDataCatalog", FakeCatalog)
    monkeypatch.setattr(trading_module, "DailyEventBacktester", FakeBacktester)

    settings = Settings(db_path=tmp_path / "missing.sqlite3", data_path=tmp_path / "data")
    settings.data_path.mkdir()
    service = TradingSummaryService(settings, research_artifact=tmp_path / "missing.json", cache_dir=tmp_path / "cache")
    payload = service.load_or_build(refresh=True)
    assert "diversified_risk_v2_1" in payload["paths"]
    assert payload["paths"]["diversified_risk_v2_1"]["curve"]
    summary = service.summary(path_name="diversified_risk_v2_1", refresh=False)
    assert summary["metrics"]["sessions"] == 2
