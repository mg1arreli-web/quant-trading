from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from quant_trading.config import Settings
from quant_trading.domain import PortfolioSnapshot, PositionSnapshot, ProposedTrade
from quant_trading.risk.gate import calculate_trade_turnover, evaluate_weights

NOW = datetime(2026, 1, 6, 14, 30, tzinfo=timezone.utc)


def test_oversized_weight_blocks_research_targets() -> None:
    allowed, events = evaluate_weights(
        {"AAPL": Decimal("0.21")},
        Settings(),
        data_complete=True,
        created_at=NOW,
        turnover=None,
        require_turnover=False,
    )

    assert allowed is False
    assert any(event.rule_name == "max_single_name_weight" and event.severity == "block" for event in events)


def test_execution_approval_requires_turnover() -> None:
    allowed, events = evaluate_weights(
        {"AAPL": Decimal("0.10")},
        Settings(),
        data_complete=True,
        created_at=NOW,
        turnover=None,
    )

    assert allowed is False
    assert any(event.rule_name == "turnover_required" for event in events)


def test_non_finite_weight_fails_closed() -> None:
    allowed, events = evaluate_weights(
        {"AAPL": Decimal("NaN")},
        Settings(),
        data_complete=True,
        created_at=NOW,
        turnover=Decimal("0"),
    )

    assert allowed is False
    assert any(event.rule_name == "finite_weights" for event in events)


def test_bootstrap_uses_separate_cap_and_requires_all_cash() -> None:
    allowed, events = evaluate_weights(
        {"AAPL": Decimal("0.20"), "MSFT": Decimal("0.20"), "NVDA": Decimal("0.20")},
        Settings(),
        data_complete=True,
        created_at=NOW,
        turnover=Decimal("0.60"),
        bootstrap=True,
        bootstrap_eligible=True,
    )
    assert allowed is True
    assert any(event.rule_name == "bootstrap_turnover" for event in events)

    blocked, blocked_events = evaluate_weights(
        {"AAPL": Decimal("0.20")},
        Settings(),
        data_complete=True,
        created_at=NOW,
        turnover=Decimal("0.20"),
        bootstrap=True,
        bootstrap_eligible=False,
    )
    assert blocked is False
    assert any(event.rule_name == "bootstrap_eligibility" for event in blocked_events)

    small_initial, small_initial_events = evaluate_weights(
        {"AAPL": Decimal("0.10")},
        Settings(),
        data_complete=True,
        created_at=NOW,
        turnover=Decimal("0.10"),
        bootstrap=False,
        bootstrap_eligible=True,
    )
    assert small_initial is False
    assert any(event.rule_name == "bootstrap_required" for event in small_initial_events)


def test_turnover_uses_rounded_trade_notional_and_off_target_liquidation() -> None:
    snapshot = PortfolioSnapshot(
        captured_at=NOW,
        source="fixture",
        account_id="paper-test",
        account_equity=Decimal("100000"),
        positions=(
            PositionSnapshot(symbol="AAPL", quantity=Decimal("100"), reference_price=Decimal("100")),
            PositionSnapshot(symbol="MSFT", quantity=Decimal("50"), reference_price=Decimal("200")),
        ),
    )
    trades = (
        ProposedTrade(
            symbol="AAPL",
            target_weight=Decimal("0.20"),
            reference_price=Decimal("100"),
            previous_quantity=Decimal("100"),
            target_quantity=Decimal("200"),
            delta_quantity=Decimal("100"),
        ),
        ProposedTrade(
            symbol="MSFT",
            target_weight=Decimal("0"),
            reference_price=Decimal("200"),
            previous_quantity=Decimal("50"),
            target_quantity=Decimal("0"),
            delta_quantity=Decimal("-50"),
        ),
    )

    assert calculate_trade_turnover(trades, snapshot) == Decimal("0.20")
