# Alpaca Multi-Horizon Market Replay

**Run time:** 2026-07-20 after the XNYS close
**Latest complete session:** 2026-07-20
**Evaluation horizons:** one month, six months, and three years
**Interpretation:** historical real-market-data replay, not a replay of live account fills

## Decision

The current framework exposes two reproducible strategy paths: a daily equal-weight portfolio and a
20-session cross-sectional momentum shadow. Both are long-only, use at most 60% gross exposure, and
cap each name at 20%. The legacy HMM, fundamental, NLP, options, and pairs paths remain frozen because
they do not have the same verified point-in-time replay contract.

The equal-weight strategy was positive over all three requested horizons: +1.36% over one month,
+2.60% over six months, and +59.63% over three years. It beat both matched 60%-exposure benchmarks
over one month and three years, but lagged both over six months. Its three-year terminal return was
stronger than the comparators, while its drawdown and volatility were also higher and its Sharpe ratio
was lower. The result therefore supports continued research, not a claim of superior risk-adjusted
alpha.

The momentum shadow returned +0.38%, -2.59%, and +19.33% over the same horizons. It lagged both
matched benchmarks over six months and three years, while rotating 87.72 times capital over three
years. The current momentum implementation is not supported for promotion beyond a shadow strategy.

## Headline results

SPY and QQQ are shown at the same 60% daily exposure as the strategy risk limit. Their residual 40%
cash earns 0%, and benchmark transaction costs are not modeled.

| Horizon | XNYS evaluation sessions | Equal weight | 20-day momentum | SPY, 60% | QQQ, 60% |
|---|---:|---:|---:|---:|---:|
| 2026-06-22 to 2026-07-20 | 20 | **+1.36%** | +0.38% | -0.36% | -3.48% |
| 2026-01-20 to 2026-07-20 | 125 | **+2.60%** | -2.59% | +4.79% | +7.53% |
| 2023-07-20 to 2026-07-20 | 752 | **+59.63%** | +19.33% | +38.24% | +46.19% |

Fully invested reference returns were -0.62%, +7.89%, and +69.30% for SPY, and -5.82%, +12.33%,
and +83.77% for QQQ. These are context only; the primary comparison matches the framework's 60%
gross-exposure limit.

## Risk and cost results

Annualized values for the one-month and six-month windows are mechanically scaled diagnostics and
should not be treated as stable forward estimates. Sharpe ratios use a 0% cash rate.

### One month

| Metric | Equal weight | 20-day momentum | SPY, 60% | QQQ, 60% |
|---|---:|---:|---:|---:|
| Annualized return | +18.59% | +4.89% | -4.42% | -36.01% |
| Maximum drawdown | -4.11% | -1.92% | -1.40% | -3.54% |
| Annualized volatility | 15.59% | 11.36% | 6.82% | 14.72% |
| Annualized Sharpe | 1.17 | 0.47 | -0.63 | -2.96 |
| Average gross exposure | 60.00% | 27.82% | 60.00% | 60.00% |
| Total turnover | 0.19x | 3.12x | n/a | n/a |
| Modeled transaction costs | $155.67 | $238.50 | not modeled | not modeled |

### Six months

| Metric | Equal weight | 20-day momentum | SPY, 60% | QQQ, 60% |
|---|---:|---:|---:|---:|
| Annualized return | +5.31% | -5.15% | +9.88% | +15.77% |
| Maximum drawdown | -10.18% | -7.80% | -5.39% | -7.12% |
| Annualized volatility | 14.07% | 10.13% | 8.53% | 13.19% |
| Annualized Sharpe | 0.44 | -0.47 | 1.15 | 1.18 |
| Average gross exposure | 60.00% | 36.31% | 60.00% | 60.00% |
| Total turnover | 1.01x | 15.52x | n/a | n/a |
| Modeled transaction costs | $956.07 | $1,354.75 | not modeled | not modeled |

### Three years

| Metric | Equal weight | 20-day momentum | SPY, 60% | QQQ, 60% |
|---|---:|---:|---:|---:|
| Annualized return | +16.97% | +6.10% | +11.46% | +13.57% |
| Maximum drawdown | -18.20% | -17.53% | -11.59% | -14.17% |
| Annualized volatility | 15.49% | 12.66% | 8.95% | 12.14% |
| Annualized Sharpe | 1.09 | 0.53 | **1.26** | 1.11 |
| Average gross exposure | 60.00% | 46.80% | 60.00% | 60.00% |
| Total turnover | 5.77x | 87.72x | n/a | n/a |
| Modeled transaction costs | $5,651.96 | $8,166.43 | not modeled | not modeled |

The equal-weight portfolio's three-year return exceeded the matched SPY comparator by 21.38
percentage points and the matched QQQ comparator by 13.44 points. That did not translate into a
better Sharpe ratio. Momentum's lower average exposure reduced volatility but did not offset its
weak returns and high turnover.

## Evaluation contract

- Strategy universe: AAPL, AMZN, GOOGL, META, MSFT, NVDA, and TSLA.
- Source: Alpaca Historical Stock Data API, `iex` feed, daily bars, `all` adjustment.
- Decisions use information visible through the actual previous XNYS session and trade at the next
  session's IEX daily-bar open. Portfolios are marked at the daily close.
- The full replay begins on 2023-06-15. The momentum strategy therefore has more than its required 20
  sessions of warm-up before every reported window.
- Each horizon is cut from the continuously running portfolio curve. It is measured from the prior
  session close through the final session close, so the framework is not artificially liquidated and
  restarted at each boundary.
- Calendar boundaries are 2026-06-20, 2026-01-20, and 2023-07-20. The one-month boundary falls on a
  non-session, so its first evaluated session is 2026-06-22; the base close is 2026-06-18 because
  2026-06-19 is an XNYS holiday.
- Initial replay capital is $100,000. Slippage is 5 basis points per trade; commission is $0.005 per
  share with a $1 minimum. Fractional shares are allowed and cash earns 0%.
- Settings fingerprint:
  `93b3718227002a6b87d3b48523dc6a4dcbb0475fac4500f93a924e16318b213c`.

## Data evidence

The source request ended at 2026-07-21 00:00 UTC and returned complete bars through 2026-07-20.
Both immutable catalog versions were reread with manifest identity, Parquet-byte digest, canonical
bar-content digest, row-count, date-range, and frozen-universe verification before the replay.

| Artifact | Rows | Sessions |
|---|---:|---:|
| Seven-symbol strategy universe | 5,425 | 775 |
| SPY and QQQ benchmarks | 1,550 | 775 |

- Strategy-universe canonical SHA-256:
  `257093b147535992cd275c08fdeea1c077dbd80cb999d8aecd8384380607a305`.
- Strategy-universe Parquet SHA-256:
  `9aa1077d1934a519ce3ba7cb882a27afafae6bc935b358f16980e8d66d3db6a0`.
- Benchmark canonical SHA-256:
  `6da864e67b4d5de02f35c45904790e9ada3204b7520461341bf45826a8ea06dc`.
- Benchmark Parquet SHA-256:
  `56c28560d0fc993e96015f4be5a05fc71b3623e8e3a3ce1b3239aa643c7b164c`.

Catalog versions:

- `alpaca-iex-all-2023-06-15-to-2026-07-20`
- `alpaca-iex-all-benchmarks-2023-06-15-to-2026-07-20`

The refreshed payload exactly matches the earlier 2026-07-15 artifacts over every overlapping row
and adds only the 2026-07-16, 2026-07-17, and 2026-07-20 sessions.

## Validation

- Full local suite: 177 passed. The backtest, Alpaca-adapter, and catalog subset contributed 35 of
  those passing tests.
- Backtest engine SHA-256:
  `bf6665200c53c91ab3628f78f7ee08f72c4fc3c535a2fb1a2342fb6157757fb8`.
- Strategy implementation SHA-256:
  `82ad02a93b7145dfa73f153b9bca827c1937d2abe643beb79c2894c9d7999313`.
- Repository HEAD: `a993cde`. The worktree also contains pre-existing uncommitted V1.3 changes; the
  backtest engine, strategy implementation, and configuration used here have no uncommitted diff.

## Limits

- The seven names are a concentrated, current mega-cap technology universe. The framework does not
  have point-in-time universe membership or survivorship-free selection evidence. Exceptional ex-post
  winners can materially inflate a historical result.
- IEX is one exchange rather than the consolidated US tape. Daily bars cannot reproduce auction
  mechanics, spreads, intraday liquidity, queue position, partial fills, market impact, broker
  rejects, taxes, or a real account's order history.
- Benchmark costs are not modeled, while strategy costs are modeled. This is conservative for the
  strategies but is not a full execution-cost comparison.
- These are three views of one historical path, not independent out-of-sample tests. No parameter
  search, walk-forward validation, regime-stratified test, or statistical alpha claim is included.
- Strong historical return does not authorize paper or real order submission. The package remains
  dry-run-only and cannot submit Alpaca orders.
