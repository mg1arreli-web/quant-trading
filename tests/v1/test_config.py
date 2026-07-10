from __future__ import annotations

import pytest
from pydantic import ValidationError

from quant_trading.config import Settings
from quant_trading.errors import SafetyViolation


def test_default_settings_are_paper_only_and_dry_run() -> None:
    settings = Settings()
    assert settings.environment == "paper"
    assert settings.dry_run is True
    assert settings.order_submission_enabled is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"environment": "live"},
        {"dry_run": False},
        {"order_submission_enabled": True},
    ],
)
def test_unsafe_settings_are_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises((SafetyViolation, ValidationError)):
        Settings(**kwargs)


def test_from_env_rejects_submission_flag(monkeypatch) -> None:
    monkeypatch.setenv("QUANT_ORDER_SUBMISSION_ENABLED", "true")
    with pytest.raises(SafetyViolation):
        Settings.from_env()
