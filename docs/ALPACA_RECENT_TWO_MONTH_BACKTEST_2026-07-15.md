# Alpaca Recent Two-Month Market Replay

**Run time:** 2026-07-16 before the XNYS open
**Evaluation window:** 2026-05-15 through 2026-07-15 (41 XNYS sessions)
**Warm-up data:** 2026-04-10 through 2026-05-14
**Interpretation:** historical real-market-data replay, not a replay of live account fills

## Decision

This window does **not** provide high-confidence evidence for either strategy. The 60%-gross daily
equal-weight portfolio lost 1.32%, and the 20-session momentum shadow lost 4.45%. Both underperformed
a 60%-exposure SPY comparator. A deterministic five-session block bootstrap produces wide return
intervals; the sample contains only 41 daily observations and one market regime.

## Data contract

- Source: Alpaca Historical Stock Data API, `iex` feed, daily bars, `all` adjustment.
- Strategy universe: AAPL, AMZN, GOOGL, META, MSFT, NVDA, TSLA. This is the project's existing
  seven-name static universe, not an optimized selection from this window.
- Benchmarks: SPY and QQQ from the same provider, feed, adjustment, and date range.
- The 20-session momentum signal receives data beginning 2026-04-10 so that the evaluation window
  starts after warm-up. Strategy decisions use D-1 information and trade at the next session's IEX
  daily-bar open.
- Universe artifact: 462 rows, 66 complete sessions. Canonical SHA-256
  `418b2ca3ee0a762820ff2da60224701a715346bd570a97e9f2b39e4da9cc2452`; Parquet SHA-256
  `d9f1119c3f595b759c29987baa54964352576bdcf25c803ec42480e990c465aa`.
- Benchmark artifact: 132 rows. Canonical SHA-256
  `b5e97ea833476fb43d3a9903220ae16667132e412bce7ff0c13a6433f16acd3d`; Parquet SHA-256
  `fe18339116e7bfc892087c04120623dc36aea41006cf34e764234517ed081503`.

The catalog reread both artifacts with manifest, Parquet-byte, canonical-content, row-count, session,
and universe verification before the replay.

## Portfolio results

| Metric | Equal weight, 60% gross | 20-day momentum, max 60% gross | SPY, 60% exposure | QQQ, 60% exposure |
|---|---:|---:|---:|---:|
| Total return | **-1.32%** | **-4.45%** | +0.73% | +0.03% |
| Maximum drawdown | -8.47% | -7.82% | -2.69% | -4.24% |
| Annualized realized volatility | 14.87% | 10.84% | 8.43% | 16.09% |
| Annualized Sharpe, 0% cash rate | -0.48 | -2.53 | +0.57 | +0.09 |
| Positive daily sessions | 43.90% | 36.59% | 56.10% | 51.22% |
| Average gross exposure | 60.00% | 31.11% | 60.00% | 60.00% |
| Average cash fraction | 40.00% | 68.95% | 40.00% | 40.00% |
| Total turnover | 34.31% | 551.49% | n/a | n/a |
| Modeled transaction costs | $305.14 | $393.47 | not modeled | not modeled |

Fully invested reference returns were +1.15% for SPY and -0.18% for QQQ. The strategy comparison uses
the 60%-exposure variants because the project risk policy caps strategy gross exposure at 60%.

Momentum held risk on 28 of 41 sessions, with an average 2.61 active names. Its average target weights
were AAPL 11.62%, TSLA 5.31%, META 3.75%, GOOGL 3.51%, NVDA 3.14%, AMZN 2.46%, and MSFT 1.32%.
Despite its lower average exposure, frequent signal rotation produced 5.51 times capital turnover and
did not protect the window's return.

## Constituent stress

| Symbol | Return | Annualized volatility | Maximum drawdown |
|---|---:|---:|---:|
| AAPL | +9.83% | 30.18% | -12.69% |
| AMZN | -4.59% | 32.09% | -17.10% |
| GOOGL | -7.46% | 31.00% | -16.24% |
| META | +10.24% | 48.12% | -14.48% |
| MSFT | -3.17% | 36.94% | -23.47% |
| NVDA | -9.77% | 41.51% | -18.49% |
| TSLA | -11.03% | 54.31% | -15.36% |

The window was volatile at the constituent level, especially for META, NVDA, and TSLA. That raises
outcome dispersion; it does not increase the number of independent observations or statistical
confidence.

## Uncertainty diagnostic

A deterministic circular moving-block bootstrap used 10,000 resamples of the 41 daily returns with a
five-session block length. This preserves a small amount of short-horizon dependence but is only a
diagnostic, not a production confidence interval.

| Series | Bootstrap 95% total-return interval | Resampled probability return > 0 |
|---|---:|---:|
| Equal weight, 60% gross | -12.55% to +11.03% | 41.20% |
| 20-day momentum | -12.11% to +3.89% | 13.80% |
| SPY, fully invested | -8.36% to +10.91% | 60.75% |
| QQQ, fully invested | -15.68% to +17.38% | 50.48% |

These broad intervals reject the claim that a volatile two-month window creates high confidence.
They do not estimate out-of-sample alpha, selection bias, or future performance.

## Execution assumptions and limits

- Initial capital is $100,000; long-only gross exposure is capped at 60% and a single name at 20%.
- Slippage is 5 basis points per trade; commission is $0.005 per share with a $1 minimum. Cash earns
  0%, and benchmark transaction costs are not modeled.
- IEX is one exchange rather than the consolidated US tape. Alpaca describes IEX as suitable for
  initial testing where precise pricing is not primary, while SIP consolidates all US exchanges:
  [Historical Stock Data](https://docs.alpaca.markets/us/docs/historical-stock-data-1).
- Daily-bar open/close replay cannot reproduce intraday liquidity, queue position, spread dynamics,
  partial fills, market impact, taxes, broker rejects, or an actual account's order history.
- Seven mega-cap technology names are concentrated and not a market-wide or survivorship-free
  universe. Forty-one sessions are insufficient for a reliable strategy-performance conclusion.

## Operational note

The market-data catalog was published successfully. The normal CLI then attempted to append a run
audit event to the pre-existing `data/ledger-v2.sqlite3` and correctly rejected that file because its
schema predates the current exact V2 contract. This analysis did not migrate, overwrite, or rely on
that stale ledger; it used verified catalog artifacts and the isolated in-process backtest engine.
