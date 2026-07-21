# Strategy V2.1 Weak-Market Resilience Study

**Date:** 2026-07-21  
**Question:** Over the past ~10 years, is V2.1 more drawdown-resilient than broad benchmarks in poor markets?  
**Artifact:** `data/strategy-v2-1-weak-market-resilience.json`  
**Generator:** `scripts/run_v21_weak_market_resilience.py`

## Short answer

**True 10-year backtest: no (data unavailable).**  
**On the longest usable complete sample (~5.2 years, 2021-05-21 → 2026-07-20): yes, more耐跌 than SPY/QQQ proxies in weak markets**, mainly because of **lower gross** and **risk-off scaling**, not because it earns more than the market.

## Why not 10 years

Alpaca IEX free history for this frozen 25-name registry:

- most symbols appear only from **~2020-07-27**;
- **KIE** has missing XNYS sessions until **2021-05-21**;
- the longest **contiguous complete 25-name** window is therefore **2021-05-21 → 2026-07-20** (~5.16y, 1294 sessions).

Catalog used:

- `alpaca-iex-v2-25-2021-05-21-to-2026-07-20-contiguous`

## Comparators

| Path | Role |
|---|---|
| `diversified_risk_v2_1` | Monthly inv-vol + risk state (candidate) |
| `spy_60_monthly` / `qqq_60_monthly` | Matched-gross style 60% benchmarks |
| `spy_98_monthly` / `qqq_98_monthly` | Costed near-full index proxies |
| `spy_100_zero_cost` / `qqq_100_zero_cost` | Near-full market DD shape (0.99 weight, zero costs; engine rejects exact 1.0 gross with residual cash/cost edge cases) |

## Full-window results (2021-05-21 → 2026-07-20)

| Path | Total return | Max DD | Sharpe | Avg gross |
|---|---:|---:|---:|---:|
| **V2.1 candidate** | **+33.3%** | **-9.4%** | **0.96** | **47.1%** |
| SPY 60% monthly | +48.3% | -15.1% | — | ~60% |
| SPY ~98% monthly (costed) | +86.2% | -24.1% | — | ~98% |
| SPY ~100% zero-cost proxy | +87.5% | -24.3% | — | ~99% |
| QQQ ~100% zero-cost proxy | higher return, deeper DD than SPY | deep | — | ~99% |

Candidate max DD is shallower than SPY 60%, SPY ~98%, and SPY ~100% proxies.

## 2022 bear (classic weak market)

| Path | Return | Max DD |
|---|---:|---:|
| **V2.1** | **-8.2%** | **-9.4%** |
| SPY 60% | -10.8% | -15.1% |
| SPY ~100% zero-cost | -18.0% | -24.3% |

V2.1 lost less and drew down less than both matched-gross and full-market SPY proxies.

## Weak-episode scan

SPY underwater episodes with market DD ≤ **-8%**: **7** episodes.  
In **7/7 (100%)**, V2.1’s path max DD was shallower than the SPY episode depth.

## Capture ratios vs SPY ~100% proxy

- Downside capture ≈ **0.33**
- Upside capture ≈ **0.34**

Both are low and similar, consistent with **risk reduction from cash/gross control**, not asymmetric “win more / lose less alpha.”

## Interpretation

1. **耐跌: yes, on available sample** relative to broad SPY/QQQ proxies in weak markets.  
2. **Not free lunch:** full-window return trails full SPY/QQQ; resilience is bought with lower exposure.  
3. **Mechanism:** 60%→30% risk-state gross + diversified sleeves + monthly cadence; average gross in this longer window was ~47%.  
4. **Not decade-validated:** cannot claim 10-year robustness on this feed/universe.  
5. **Bias:** 2026-selected tickers and IEX-only bars remain.

## Decision

- Do **not** market V2.1 as a 10-year broad-market outperformance strategy.  
- It **is** historically consistent with a **defensive, lower-gross risk path** that drew down less than SPY/QQQ in weak regimes inside 2021–2026.  
- Next evidence still belongs to the **forward-shadow** protocol, not more in-sample retuning.
