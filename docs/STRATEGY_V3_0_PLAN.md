# Strategy V3.0 — Nasdaq Tech Core + Multi-Instrument Hedge

> **Historical design only.** A 2026-08-19 audit found hard-cap, cadence, fingerprint,
> point-in-time-universe, and synthetic-option evidence defects. The corrected design is
> `STRATEGY_V3_1_AUDIT_AND_DESIGN.md`.

**Status:** research candidate, semi-weekly cadence, no order submission.
**Date:** 2026-08-02
**Predecessor:** V2.1 (diversified-risk, monthly, 25-symbol, QQQ-correlated)

## Motivation

V2.1's weakness analysis showed that the 7-name equal-weight and momentum paths had QQQ
correlations of 0.7–0.9, concentrated growth beta, and no meaningful downside protection.
The user requirement: "Nasdaq tech mainline + hedge, richer instruments (options, VIX),
higher frequency (semi-weekly), materially lower index correlation."

V3.0 redesigns every layer: universe, regime detection, sleeve construction, cadence, and
adds a synthetic put overlay and VIX-futures tail hedge.

## Universe (40 traded + 1 synthetic + 4 benchmark)

| Sleeve | Symbols | Purpose |
|---|---|---|
| **tech_core** (26) | AAPL MSFT NVDA GOOGL AMZN META TSLA AVGO AMD QCOM INTC MU MRVL TSM ASML KLAC LRCX AMAT TXN CRM ORCL ADBE NFLX PANW CRWD SMCI | Nasdaq mainline: mega-caps + semiconductor equipment + software |
| **volatility_hedge** (3) | VIXY UVXY VXX | VIX futures ETFs — tail hedge with negative carry |
| **defensive_hedge** (7) | GLD TLT IEF UUP XLP XLU XLV | Gold, duration, dollar, defensive sectors |
| **put_overlay** (1 synthetic) | QQQPUT | Black-Scholes marked rolling 5% OTM monthly QQQ put index |
| **benchmark_only** (4) | QQQ SPY IWM VIX | Regime inputs and comparison baselines |

Data: yfinance auto-adjusted daily bars, XNYS sessions 2019-07-01 → 2026-07-31, 40 symbols,
1,781 sessions, complete (no missing values). SHA-256 verified catalog at
`data/yfinance_daily_v3/yf-v3-40-2019-07-01-to-2026-07-31/`.

## Regime Detection

Computed at each decision session T (information through T close):

```
risk_on  = QQQ > SMA100(QQQ) AND VIX < 20 AND VIX5/VIX21 < 1.15
neutral  = QQQ > SMA100(QQQ) AND (VIX > 20 OR VIX5/VIX21 > 1.15)
risk_off = QQQ < SMA100(QQQ) OR VIX > 30 OR (VIX5/VIX21 > 1.15 AND VIX > 24)
crisis   = (QQQ < SMA100(QQQ) AND VIX > 35) OR SPY_21d_vol > 40%
```

Emergency override: if VIX5/VIX21 > 1.35 AND VIX > 28 AND regime ∈ {risk_off, crisis}
while the last applied regime was {risk_on, neutral}, force crisis budgets immediately
(without waiting for the next scheduled rebalance).

## Sleeve Budgets (gross exposure by regime)

| Regime | Core | Vol Hedge | Put Overlay | Defensive | Total |
|---|---:|---:|---:|---:|---:|
| risk_on | 0.90 | 0.03 | 0.005 | 0.05 | 0.985 |
| neutral | 0.68 | 0.05 | 0.007 | 0.08 | 0.817 |
| risk_off | 0.32 | 0.09 | 0.010 | 0.12 | 0.540 |
| crisis | 0.12 | 0.14 | 0.015 | 0.10 | 0.375 |

Within the core sleeve: inverse-volatility weighted, capped at 12% per name, top-12 by
composite momentum rank (21d × 0.30 + 63d × 0.35 + 126d × 0.35), with a trend gate
(close > SMA50) and a buffer rule (keep names ranked ≤ 16 if previously held).

Within the vol sleeve: UVXY share = {0%, 15%, 40%, 60%} by regime; remainder to VIXY.

Within the defensive sleeve: equal inverse-vol across names whose close > SMA100.

## Synthetic Put Overlay

A self-financing index of a rolling 5% OTM, 21-session QQQ put, Black-Scholes marked:

- IV proxy = max(VIX/100, 1.1 × 21d realized vol of QQQ), clipped to [12%, 150%].
- Strike = prior close × 0.95 on the first XNYS session of each month.
- Minimum market quote floor = max($0.05, 0.05% × QQQ price) to avoid fake convexity.
- 1% roll cost applied at each monthly roll.
- The put is **not** an engine-traded symbol. It is a returns overlay: each session's
  equity is multiplied by `1 + put_weight × daily_put_return`, where `put_weight` comes
  from the latest schedule entry. This models a constant-budget tail hedge without
  share-count distortion.

## Cadence

Semi-weekly: execution on Tuesday and Friday XNYS sessions (decision at the prior close).
Emergency derisk fires on any session when triggered. Turnover cap: 50% gross per rebalance
(achieved by blending toward the target).

## Deep-Learning Overlay (optional, not in default)

A walk-forward signal pipeline (LightGBM + HistGradientBoosting + MLP ensemble, refit
quarterly, 5-session embargo) was trained on WSL (20-core CPU). Results:

- 3-model ensemble rank IC: −0.006 (negative); HistGBR-only IC: +0.004.
- Long-short annualized spread: ensemble −7.0%, HistGBR +1.8%.
- Backtest with 30% HistGBR blend: CAGR 29.2% vs 31.1% without DL (degradation).

**Decision:** DL is not included in the V3.0 default. The signal is too weak to justify
the added turnover and model risk. Historical local signals may remain for audit, but the trainer
was retired because its output lacks the V3.1 generated-at and train-cutoff provenance contract.

## Implementation

- `src/quant_trading/strategy/v3.py` — universe, spec, regime, momentum, schedule builder,
  synthetic put index, strategy replay class, put overlay factor.
- `scripts/v3/fetch_v3_data.py` — yfinance catalog builder with SHA-256 manifest.
- `scripts/v3/run_v3_research.py` — research runner with sweep CLI, sleeve attribution,
  paired block bootstrap, sub-period table.
- `scripts/v3/DL_SPEC.md` — superseded deep-learning task specification retained for audit context.

## Evidence Limits

Single historical sample (yfinance auto-adjusted, single-source), 2026-selected universe
(survivorship bias in tech names), zero cash yield, synthetic put marks (not actual fills),
same-sample regime thresholds. Forward shadow required before any paper-path design review.
