from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant_trading.calendar import session_open, sessions_in_range
from quant_trading.errors import DataValidationError
from quant_trading.research.backtest import StrategyContext
from quant_trading.strategy.v3 import (
    DynamicUniverseSpec,
    NasdaqTechHedgeStrategy,
    V3Spec,
    _cap_weights,
    _normalize_membership_events,
    assess_update_readiness,
    build_target_schedule,
    membership_at,
    v3_fingerprint,
)


def _market_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    market_sessions = sessions_in_range(date(2023, 1, 3), date(2024, 9, 30))
    index = pd.DatetimeIndex([pd.Timestamp(session, tz="UTC") for session in market_sessions])
    n = len(index)
    steps = np.arange(n, dtype=float)
    close = pd.DataFrame(
        {
            "ALPHA": 30.0 * np.exp(steps * 0.0010),
            "BETA": 35.0 * np.exp(steps * 0.0007),
            "NEW": 20.0 * np.exp(steps * 0.0018),
            "QQQ": 300.0 * np.exp(steps * 0.0008),
            "SPY": 400.0 * np.exp(steps * 0.0005),
            "VIX": np.full(n, 15.0),
            "GLD": 180.0 * np.exp(steps * 0.0002),
            "TLT": 100.0 * np.exp(steps * 0.0001),
            "IEF": 95.0 * np.exp(steps * 0.0001),
            "UUP": 28.0 * np.exp(steps * 0.0001),
            "XLP": 70.0 * np.exp(steps * 0.0002),
            "XLU": 65.0 * np.exp(steps * 0.0001),
            "XLV": 130.0 * np.exp(steps * 0.0002),
            "VIXY": 20.0 * np.exp(steps * -0.0005),
            "UVXY": 15.0 * np.exp(steps * -0.0008),
            "VXX": 25.0 * np.exp(steps * -0.0006),
            "IWM": 190.0 * np.exp(steps * 0.0003),
        },
        index=index,
    )
    open_ = close * 0.999
    volume = pd.DataFrame(2_000_000.0, index=index, columns=close.columns)
    volume["VIX"] = 0.0
    available_at = pd.DataFrame(
        {column: index + pd.Timedelta(hours=23) for column in close.columns},
        index=index,
    )
    return close, open_, volume, available_at


def test_hard_cap_leaves_unallocatable_budget_in_cash() -> None:
    weights = _cap_weights(
        {"A": 1.0, "B": 0.9},
        budget=0.90,
        cap=0.12,
        vols={"A": 0.2, "B": 0.3},
        vol_floor=0.1,
    )
    assert max(weights.values()) <= 0.12
    assert sum(weights.values()) == pytest.approx(0.24)


def test_engine_weight_quantization_never_rounds_a_hard_cap_up() -> None:
    decision_session = pd.Timestamp("2024-01-05", tz="UTC")
    strategy = NasdaqTechHedgeStrategy(
        V3Spec(),
        {decision_session.date(): {"ALPHA": 0.1200009, "BETA": 0.1199999}},
        "test-fingerprint",
    )
    decision = strategy(
        StrategyContext(
            history=pd.DataFrame(),
            decision_session=decision_session,
            execution_session=pd.Timestamp("2024-01-08", tz="UTC"),
        )
    )
    weights = decision.weight_map()
    assert float(weights["ALPHA"]) == pytest.approx(0.12)
    assert float(weights["BETA"]) == pytest.approx(0.119999)
    assert float(sum(weights.values())) <= 0.24


def test_fingerprint_binds_material_spec_and_data_inputs() -> None:
    spec = V3Spec()
    changed = replace(spec, vix_stress=29.0)
    assert v3_fingerprint(spec, catalog_sha="a", universe_sha="u") != v3_fingerprint(
        changed,
        catalog_sha="a",
        universe_sha="u",
    )
    assert v3_fingerprint(spec, catalog_sha="a", universe_sha="u") != v3_fingerprint(
        spec,
        catalog_sha="b",
        universe_sha="u",
    )
    assert v3_fingerprint(spec, implementation_sha="code-a") != v3_fingerprint(
        spec,
        implementation_sha="code-b",
    )


def test_bitemporal_membership_requires_effective_and_known_time() -> None:
    events = _normalize_membership_events(
        pd.DataFrame(
            [
                {
                    "event_id": "new-membership",
                    "symbol": "NEW",
                    "effective_from": "2024-01-02",
                    "effective_to": None,
                    "known_at": "2024-01-08T15:00:00Z",
                    "is_member": True,
                }
            ]
        )
    )
    before = membership_at(
        events,
        ["NEW"],
        decision_session=pd.Timestamp("2024-01-05", tz="UTC"),
        decision_cutoff=pd.Timestamp("2024-01-08T14:30:00Z"),
    )
    after = membership_at(
        events,
        ["NEW"],
        decision_session=pd.Timestamp("2024-01-08", tz="UTC"),
        decision_cutoff=pd.Timestamp("2024-01-09T14:30:00Z"),
    )
    assert before == {"NEW": False}
    assert after == {"NEW": True}


def test_bitemporal_membership_applies_latest_known_interval_revision() -> None:
    events = _normalize_membership_events(
        pd.DataFrame(
            [
                {
                    "event_id": "alpha-membership",
                    "symbol": "ALPHA",
                    "effective_from": "2024-01-01",
                    "effective_to": None,
                    "known_at": "2024-01-01T12:00:00Z",
                    "is_member": True,
                },
                {
                    "event_id": "alpha-membership",
                    "symbol": "ALPHA",
                    "effective_from": "2024-01-01",
                    "effective_to": "2024-06-01",
                    "known_at": "2024-08-01T12:00:00Z",
                    "is_member": True,
                },
            ]
        )
    )
    result = membership_at(
        events,
        ["ALPHA"],
        decision_session=pd.Timestamp("2024-07-01", tz="UTC"),
        decision_cutoff=pd.Timestamp("2024-09-01T13:30:00Z"),
    )
    assert result == {"ALPHA": False}


def test_dynamic_selector_admits_new_catalog_equity_and_preserves_caps() -> None:
    close, open_, volume, available_at = _market_frames()
    spec = replace(
        V3Spec(),
        eval_start=close.index[300].date(),
        top_n=2,
        buffer_keep=3,
        universe=DynamicUniverseSpec(min_history_sessions=252, min_selected_names=2),
    )
    schedule, diagnostics = build_target_schedule(
        close,
        open_,
        spec,
        volume=volume,
        available_at=available_at,
    )
    assert schedule
    latest = diagnostics.iloc[-1]
    assert latest["candidate_count"] == 3
    assert latest["eligible_count"] == 3
    assert "NEW" in latest["selected_core_symbols"]
    assert latest["availability_mode"] == "observed"
    assert latest["membership_uncovered"] == 3
    for weights in schedule.values():
        assert max((weights.get(symbol, 0.0) for symbol in ("ALPHA", "BETA", "NEW"))) <= 0.12 + 1e-9
    assert diagnostics["gross"].le(diagnostics["gross_limit"] + 1e-9).all()
    assert diagnostics["core_gross"].le(diagnostics["core_limit"] + 1e-9).all()
    assert diagnostics["volatility_gross"].le(diagnostics["volatility_limit"] + 1e-9).all()
    assert diagnostics["put_gross"].le(diagnostics["put_limit"] + 1e-9).all()
    assert diagnostics["defensive_gross"].le(diagnostics["defensive_limit"] + 1e-9).all()


def test_sparse_membership_file_is_labeled_incomplete() -> None:
    close, open_, volume, available_at = _market_frames()
    spec = replace(V3Spec(), eval_start=close.index[300].date())
    events = pd.DataFrame(
        [
            {
                "event_id": "alpha-all-history",
                "symbol": "ALPHA",
                "effective_from": "2020-01-01",
                "effective_to": None,
                "known_at": "2020-01-01T00:00:00Z",
                "is_member": True,
            }
        ]
    )
    _, diagnostics = build_target_schedule(
        close,
        open_,
        spec,
        volume=volume,
        available_at=available_at,
        membership_events=events,
    )
    assert diagnostics["membership_mode"].eq("bitemporal_incomplete").all()
    assert diagnostics["membership_uncovered"].eq(2).all()


def test_monthly_cadence_uses_every_first_market_session() -> None:
    close, open_, volume, available_at = _market_frames()
    spec = replace(
        V3Spec(),
        eval_start=close.index[260].date(),
        monthly_cadence=True,
        universe=DynamicUniverseSpec(min_history_sessions=252),
    )
    _, diagnostics = build_target_schedule(
        close,
        open_,
        spec,
        volume=volume,
        available_at=available_at,
    )
    execution = pd.to_datetime(diagnostics["execution_session"])
    assert not execution.empty
    assert execution.dt.to_period("M").is_unique
    for timestamp in execution:
        month = close.index[(close.index.year == timestamp.year) & (close.index.month == timestamp.month)]
        assert timestamp.date() == month[0].date()


def test_future_available_bar_is_rejected() -> None:
    close, open_, volume, available_at = _market_frames()
    available_at.loc[:, :] = close.index[-1] + pd.Timedelta(days=30)
    spec = replace(
        V3Spec(),
        eval_start=close.index[300].date(),
        universe=DynamicUniverseSpec(min_history_sessions=252),
    )
    with pytest.raises(DataValidationError, match="not available before decision cutoff"):
        build_target_schedule(
            close,
            open_,
            spec,
            volume=volume,
            available_at=available_at,
        )


def test_dl_signal_requires_generation_and_training_cutoffs() -> None:
    close, open_, volume, available_at = _market_frames()
    spec = replace(V3Spec(), eval_start=close.index[300].date())
    with pytest.raises(DataValidationError, match="missing causal columns"):
        build_target_schedule(
            close,
            open_,
            spec,
            volume=volume,
            available_at=available_at,
            dl_signals=pd.DataFrame([{"session": close.index[300], "symbol": "NEW", "score": 0.9}]),
        )


def test_update_readiness_computes_hashed_evidence_thresholds(tmp_path: Path) -> None:
    fingerprint = "v3-test-fingerprint"
    preregistration_path = tmp_path / "preregistration.json"
    preregistration_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "candidate_fingerprint": fingerprint,
                "registered_at_utc": "2026-08-02T00:00:00Z",
                "evaluation_start": "2026-08-03",
                "primary_metric": "net_excess_return_after_costs",
                "max_drawdown_guardrail_pp": 0.05,
                "cost_stress_bps": 10,
                "family_size": 1,
            }
        )
    )
    preregistration_sha = hashlib.sha256(preregistration_path.read_bytes()).hexdigest()
    evaluation_path = tmp_path / "evaluation.json"
    evaluation_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "candidate_fingerprint": fingerprint,
                "preregistration_sha256": preregistration_sha,
                "window_start": "2026-08-03",
                "window_end": "2027-02-03",
                "generated_at_utc": "2027-02-03T23:00:00Z",
                "net_excess_return_after_costs": 0.02,
                "candidate_max_drawdown": -0.30,
                "baseline_max_drawdown": -0.28,
                "slippage_10bps_net_excess_return": 0.01,
                "hard_cap_breaches": 0,
            }
        )
    )
    evaluation_sha = hashlib.sha256(evaluation_path.read_bytes()).hexdigest()
    shadow_path = tmp_path / "shadow.json"
    shadow_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "candidate_fingerprint": fingerprint,
                "evaluation_sha256": evaluation_sha,
                "window_start": "2027-02-04",
                "window_end": "2027-08-05",
                "generated_at_utc": "2027-08-05T23:00:00Z",
                "sessions": 126,
                "violation_count": 0,
            }
        )
    )
    ready = assess_update_readiness(
        as_of=date(2027, 8, 19),
        latest_session=date(2027, 8, 18),
        candidate_fingerprint=fingerprint,
        catalog_hash_bound=True,
        adjustment_policy_bound=True,
        availability_verified=True,
        bitemporal_membership=True,
        preregistration_path=preregistration_path,
        evaluation_path=evaluation_path,
        shadow_path=shadow_path,
    )
    blocked = assess_update_readiness(
        as_of=date(2027, 8, 19),
        latest_session=date(2027, 8, 18),
        candidate_fingerprint=fingerprint,
        catalog_hash_bound=True,
        adjustment_policy_bound=True,
        availability_verified=True,
        bitemporal_membership=False,
        preregistration_path=preregistration_path,
        evaluation_path=evaluation_path,
        shadow_path=shadow_path,
    )
    assert ready["all_gates_passed"] is False
    assert ready["auto_promote"] is False
    assert ready["historical_result_eligible_for_promotion"] is False
    assert ready["next_gate"] == "independent_anchor"
    assert all(
        gate["passed"]
        for gate in ready["gates"]
        if gate["id"] != "independent_anchor"
    )
    assert blocked["all_gates_passed"] is False
    assert blocked["next_gate"] == "universe"


def test_decision_cutoff_uses_exchange_calendar_open() -> None:
    opened = pd.Timestamp(session_open(date(2024, 1, 8)))
    assert opened.tzinfo is not None
    assert opened == pd.Timestamp("2024-01-08T14:30:00Z")


@pytest.mark.parametrize(
    "mode_args",
    [
        ["--synthetic-put-scenario"],
        ["--hedge-scale", "0"],
        ["--cadence", "monthly"],
        ["--slippage-bps", "10"],
    ],
)
def test_noncanonical_replay_cannot_overwrite_default_artifact(mode_args: list[str]) -> None:
    repo = Path(__file__).resolve().parents[2]
    completed = subprocess.run(
        [
            sys.executable,
            str(repo / "scripts" / "v3" / "run_v3_research.py"),
            *mode_args,
            "--out",
            str(repo / "data" / "strategy-v3-1-dynamic.json"),
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2
    assert "cannot overwrite the default V3.1 artifact" in completed.stderr
