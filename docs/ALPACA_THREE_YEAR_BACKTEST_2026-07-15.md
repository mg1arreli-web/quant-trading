# Alpaca Three-Year Market Replay

**Run time:** 2026-07-16 before the XNYS open
**Evaluation window:** 2023-07-17 through 2026-07-15 (752 XNYS sessions)
**Warm-up data:** 2023-06-15 through 2023-07-14
**Interpretation:** historical real-market-data replay, not a replay of live account fills

## Decision

Over this three-year window, the 60%-gross daily equal-weight portfolio returned 64.29% and exceeded
the terminal wealth of matched 60%-exposure SPY and QQQ comparators. It did so with higher volatility
and drawdown, and its zero-cash-rate Sharpe ratio was lower than both comparators. The paired
bootstrap intervals for annualized active return still cross zero, so the result is not 95%-confidence
evidence of benchmark-relative alpha.

The 20-session momentum shadow returned 21.60%. It lagged both matched-exposure benchmarks, rotated
88.19 times capital, and spent an average 53.26% in cash. This implementation is not supported by the
three-year result.

## Data contract

- Source: Alpaca Historical Stock Data API, `iex` feed, daily bars, `all` adjustment.
- Strategy universe: AAPL, AMZN, GOOGL, META, MSFT, NVDA, TSLA—the project's existing static
  seven-name universe, not a set selected by this replay.
- Benchmarks: SPY and QQQ from the same provider, feed, adjustment, and date range.
- Decisions use D-1 information and trade at the next session's IEX daily-bar open. Data begins
  2023-06-15 so the 20-session momentum signal is warm before evaluation starts.
- Universe artifact: 5,404 rows, 772 complete sessions. Canonical SHA-256
  `5618ba5f9e543f49e0569f7dcce2c3adde9490abbf08cbc35c40e44ffd577b01`; Parquet SHA-256
  `f659777216317b2c4d4dbffb22e7af8d4cc7cf0ecf7d6f614ec607a42f5c2444`.
- Benchmark artifact: 1,544 rows. Canonical SHA-256
  `45f84256705c088ffd8cbe4585ed7c5621d1f0d4ab696d9cf4d5be44740ba948`; Parquet SHA-256
  `326dc726d11995c93a991ff53093666ce86d8928b135795c2ebad62f34a987f0`.

The catalog reread both artifacts and revalidated manifest identity, Parquet bytes, canonical bar
content, row count, session coverage, and fixed-universe completeness before the replay.

## Portfolio results

| Metric | Equal weight, 60% gross | 20-day momentum, max 60% gross | SPY, 60% exposure | QQQ, 60% exposure |
|---|---:|---:|---:|---:|
| Total return | **+64.29%** | **+21.60%** | +40.71% | +50.36% |
| Annualized return | **+17.97%** | +6.73% | +12.04% | +14.54% |
| Maximum drawdown | -18.20% | -17.53% | -11.59% | -14.17% |
| Annualized realized volatility | 15.47% | 12.65% | 8.94% | 12.12% |
| Annualized Sharpe, 0% cash rate | 1.15 | 0.58 | **1.32** | 1.19 |
| Positive daily sessions | 53.59% | 50.27% | 57.18% | 57.71% |
| Average gross exposure | 60.00% | 46.75% | 60.00% | 60.00% |
| Average cash fraction | 39.99% | 53.26% | 40.00% | 40.00% |
| Total turnover | 5.76x | 88.19x | n/a | n/a |
| Modeled transaction costs | $5,650.23 | $8,183.19 | not modeled | not modeled |

Fully invested SPY returned 74.37% and fully invested QQQ returned 92.60%. The primary comparison uses
60%-exposure variants because the project risk policy caps strategy gross exposure at 60%. Cash earns
0%, and benchmark transaction costs are not modeled.

The equal-weight strategy's higher terminal return did not translate into superior risk-adjusted
performance: its drawdown exceeded matched SPY by 6.61 percentage points and matched QQQ by 4.03
points, while its Sharpe ratio was lower than both.

## Period returns

2023 and 2026 are partial periods bounded by the evaluation dates.

| Period | Equal weight | Momentum | SPY, 60% | QQQ, 60% |
|---|---:|---:|---:|---:|
| 2023-07-17 to 2023-12-29 | +4.04% | -11.85% | +3.99% | +5.13% |
| 2024 | +32.61% | +32.68% | +14.48% | +15.11% |
| 2025 | +15.09% | +4.84% | +10.72% | +12.69% |
| 2026-01-02 to 2026-07-15 | +3.46% | -0.84% | +6.76% | +10.26% |

Momentum was active on 698 of 752 sessions and held an average 4.12 names. Average target weights
ranged from 5.16% in MSFT to 8.19% in GOOGL. Its high turnover and 8.18% modeled-cost burden relative
to evaluation starting capital are material weaknesses.

## Benchmark-relative evidence

Paired same-day relative returns were resampled with a deterministic 20-session circular block,
10,000 draws. Relative total return compares terminal wealth ratios rather than subtracting headline
percentages.

| Strategy vs benchmark | Realized relative total return | Annualized active return | 95% bootstrap annualized-active interval | P(outperform) |
|---|---:|---:|---:|---:|
| Equal weight vs SPY 60% | +16.76% | +5.33% | -3.45% to +14.84% | 87.52% |
| Equal weight vs QQQ 60% | +9.27% | +3.01% | -4.11% to +10.48% | 79.61% |
| Momentum vs SPY 60% | -13.58% | -4.77% | -14.66% to +6.82% | 19.86% |
| Momentum vs QQQ 60% | -19.13% | -6.87% | -16.36% to +3.88% | 10.21% |

The equal-weight outcome is encouraging as a fixed replay result, but neither active-return interval
excludes zero. The bootstrap assumes the observed three-year regime and static universe are
representative; it does not correct selection, survivorship, or model-choice bias.

For absolute returns, the equal-weight bootstrap annualized-return interval was +0.93% to +37.77%
with 98.14% positive resamples. Momentum's was -8.18% to +24.92% with 80.31% positive resamples.
Absolute-return confidence must not be mistaken for benchmark-relative alpha confidence.

## Constituent context

| Symbol | Total return | Annualized return | Annualized volatility | Maximum drawdown |
|---|---:|---:|---:|---:|
| AAPL | +74.17% | +20.29% | 26.40% | -33.25% |
| AMZN | +89.27% | +23.67% | 31.08% | -30.85% |
| GOOGL | +198.26% | +43.89% | 29.91% | -29.75% |
| META | +122.74% | +30.56% | 37.16% | -34.17% |
| MSFT | +17.26% | +5.44% | 24.43% | -34.62% |
| NVDA | +368.27% | +67.20% | 46.90% | -36.93% |
| TSLA | +40.13% | +11.89% | 58.28% | -53.76% |

The static universe contains several exceptional ex-post winners, especially NVDA and GOOGL. Because
the project does not provide point-in-time constituent membership or a survivorship-free selection
record, this table is a major limitation on generalizing the equal-weight result.

## Execution assumptions and limits

- Initial capital is $100,000; the long-only gross cap is 60% and the single-name cap is 20%.
- Slippage is 5 basis points per trade; commission is $0.005 per share with a $1 minimum.
- IEX is one exchange rather than the consolidated US tape. Alpaca describes it as an initial-testing
  feed representing approximately 2.5% of market volume; SIP consolidates all US exchanges:
  [Historical Stock Data](https://docs.alpaca.markets/us/docs/historical-stock-data-1).
- Daily-bar replay cannot reproduce intraday liquidity, spread, queue position, partial fills, market
  impact, broker rejects, taxes, or actual account order history.
- The backtest is one historical path with fixed parameters. It is not a walk-forward study and does
  not demonstrate future returns or investable alpha.

## Comparison with the recent two-month window

The same equal-weight strategy returned -1.32% in the 2026-05-15 to 2026-07-15 stress window but
+64.29% over the three-year window. Momentum returned -4.45% in the short window and +21.60% over
three years. This divergence demonstrates strong window dependence and is a reason to retain both
reports rather than selecting only the favorable horizon.

## Retrospective

The existing verified catalog and event backtester were sufficient, so no one-off source script or
new dependency was added. The reusable evidence is the content hashes, fixed settings, paired
benchmark method, regression gates, and this report. The stale default ledger remains isolated and
was not migrated or overwritten.
