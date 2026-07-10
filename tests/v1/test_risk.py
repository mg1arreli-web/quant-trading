from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from quant_trading.config import Settings
from quant_trading.risk.gate import evaluate_weights


def test_oversized_weight_blocks_plan() -> None:
    allowed, events = evaluate_weights(
        {"AAPL": Decimal("0.21")},
        Settings(),
        data_complete=True,
        created_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
    )

    assert allowed is False
    assert any(event.rule_name == "max_single_name_weight" and event.severity == "block" for event in events)


def test_incomplete_data_blocks_plan() -> None:
    allowed, events = evaluate_weights(
        {"AAPL": Decimal("0.10")},
        Settings(),
        data_complete=False,
        created_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
    )

    assert allowed is False
    assert any(event.rule_name == "data_complete" for event in events)


def test_negative_weight_and_turnover_block_plan() -> None:
    allowed, events = evaluate_weights(
        {"AAPL": Decimal("-0.01")},
        Settings(),
        data_complete=True,
        created_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
        turnover=Decimal("0.21"),
    )

    assert allowed is False
    assert {event.rule_name for event in events} >= {"long_only", "max_daily_turnover"}
