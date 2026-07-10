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
    assert settings.db_path.name == "ledger-v2.sqlite3"
    assert settings.max_bootstrap_turnover == settings.max_gross_exposure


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


def test_settings_fingerprint_ignores_local_paths(tmp_path) -> None:
    first = Settings(db_path=tmp_path / "one.sqlite3", data_path=tmp_path / "one")
    second = Settings(db_path=tmp_path / "two.sqlite3", data_path=tmp_path / "two")

    assert first.fingerprint() == second.fingerprint()


def test_bootstrap_cap_cannot_exceed_gross_limit() -> None:
    with pytest.raises(SafetyViolation, match="bootstrap turnover"):
        Settings(max_gross_exposure="0.50", max_bootstrap_turnover="0.60")
