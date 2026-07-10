"""Simple, reproducible benchmark and shadow signal generators."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd

from ..errors import DataValidationError, InsufficientHistoryError


def equal_weight(symbols: list[str], gross_exposure: Decimal) -> dict[str, Decimal]:
    """Allocate an equal fraction of gross exposure to every symbol."""
    if not symbols:
        raise DataValidationError("cannot allocate an empty universe")
    per_symbol = gross_exposure / Decimal(len(symbols))
    return {symbol: per_symbol for symbol in sorted(symbols)}


def momentum_shadow_weights(
    history: pd.DataFrame,
    lookback: int,
    gross_exposure: Decimal,
    max_single_name_weight: Decimal | None = None,
) -> dict[str, Decimal]:
    """Compute long-only cross-sectional risk-adjusted momentum weights.

    This function is deliberately a *shadow* signal generator. It has no broker access.
    """
    if lookback < 2:
        raise ValueError("lookback must be at least two")
    pivot = history.pivot(index="session", columns="symbol", values="close").sort_index()
    if len(pivot) < lookback + 1:
        raise InsufficientHistoryError("insufficient history for momentum lookback")
    window = pivot.tail(lookback + 1)
    if window.isna().any().any():
        raise DataValidationError("momentum lookback requires a complete fixed-universe cross-section")
    returns = window.pct_change(fill_method=None).dropna(how="all")
    total_return = window.iloc[-1] / window.iloc[0] - 1
    volatility = returns.std().replace(0, pd.NA)
    scores = (total_return / volatility).dropna()
    positive = scores[scores > 0]
    if positive.empty or float(positive.sum()) <= 0:
        return {}
    normalized = positive / positive.sum()
    raw_weights = {symbol: gross_exposure * Decimal(str(weight)) for symbol, weight in normalized.items()}
    if max_single_name_weight is None:
        return raw_weights
    return {symbol: min(weight, max_single_name_weight) for symbol, weight in raw_weights.items()}
