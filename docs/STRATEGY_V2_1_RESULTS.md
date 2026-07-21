# Strategy V2.1 Results

**Decision:** engineering freeze passed; `diversified-risk-v2.1` is eligible only for a new forward-shadow
cohort. It is not validated alpha, not promoted to `plan` or `dry-run`, and cannot submit orders.

## Reproducible Evidence

- Artifact: `data/strategy-v2-research-v2-1.json`
- Artifact SHA-256: `e4df45c9b0e6db6defa463811c781194a9d99b0b9f24e0d2f30e62008917bb81`
- Research runner SHA-256: `0b023e1a2421d3b58777330375b9702745dccca4950efb345e5e9fa4710a3278`
- Backtest engine SHA-256: `2cf906b1f0ebba34c585d16133751a78e86525031e0e872ba9524eb0896e6596`
- Strategy implementation SHA-256: `b666d51a48dee4ccaffcfc90c36c2da40deec2239caaf70a3f65e0687e6b041b`
- Benchmark implementation SHA-256: `82ad02a93b7145dfa73f153b9bca827c1937d2abe643beb79c2894c9d7999313`
- Universe SHA-256: `6a35bb3877efe75fca17dfd73dbbc392fbc976f67e99a7b59a2f1a15ff35a59c`
- Catalog canonical SHA-256: `92fa133e678299d7de8f286310d8aeddcc5a312322195ac3131bd7041a95d46d`
- Catalog Parquet SHA-256: `2d3986c7190023409239f24355f4c451d5ac7e5b92c1b62f835f38419345adb3`
- Catalog: 28,475 rows, 25 symbols, 2022-01-03 through 2026-07-20
- Clock: D-1 close information, next XNYS open execution
- Costs: 5 bps slippage, `$0.005/share`, `$1` minimum, zero cash return
- Bootstrap: paired 20-session circular blocks, 10,000 draws, seed `20260720`

V2.0 artifacts remain historical process evidence and are not overwritten by this freeze.

## Candidate Definition

`diversified-risk-v2.1` is the pruned default:

- monthly rebalance cadence;
- inverse-volatility sleeve allocation;
- lagged SPY risk-state scale (60% → 30% gross when risk-off);
- binary trend filter disabled (shadow diagnostics only).

The weekly V2.0 sibling remains labeled `diversified_risk_v2_weekly` / `diversified-risk-v2` for cadence
sensitivity only.

## Three-Year Primary Paths

| Path | Net return | Sharpe | Max drawdown | Turnover | Costs |
|---|---:|---:|---:|---:|---:|
| **V2.1 candidate (monthly risk)** | **+28.49%** | **1.48** | **-5.76%** | **2.33x** | **$940.23** |
| V2.1 zero-cost | +29.47% | 1.53 | -5.71% | 2.33x | $0 |
| Monthly diversified passive | +34.97% | 1.44 | -8.96% | 0.82x | $845.23 |
| Monthly inv-vol fixed 57% | +31.46% | 1.45 | -8.25% | 1.28x | $871.98 |
| Monthly inv-vol 60% (no risk state) | +33.38% | 1.45 | -8.68% | 1.34x | $876.99 |
| Weekly V2.0 risk sibling | +25.18% | 1.33 | -6.18% | 4.63x | $3,737.88 |
| Monthly 60% SPY | +37.96% | 1.26 | -11.53% | 0.27x | $52.11 |

Metrics cover the continuous curve after the 2023-07-20 boundary through 2026-07-20 (752 sessions).

## Cadence Sensitivity

Relative to the weekly sibling, the monthly candidate gained `3.31pp`, cut turnover by about half, and
cut modeled costs by about 75%. The paired bootstrap 95% interval for monthly minus weekly is
`[-0.27pp, +7.39pp]` with probability above zero `96.26%`. The interval still crosses zero, so cadence is
treated as a cost-control freeze, not a statistically proven timing edge.

## Uncertainty Versus Matched Monthly Controls

| Comparison (candidate minus control) | Observed | 95% interval | P(diff > 0) |
|---|---:|---:|---:|
| Monthly passive | -6.48pp | [-17.23pp, +1.41pp] | 5.63% |
| Monthly fixed-57% inv-vol | -2.97pp | [-11.35pp, +3.64pp] | 20.25% |
| Monthly inv-vol 60% | -4.89pp | [-14.44pp, +2.37pp] | 10.45% |
| Monthly 60% SPY | -9.47pp | [-35.57pp, +9.41pp] | 18.11% |

All control comparisons have intervals that cross zero or are negative. The candidate's edge is lower
drawdown, not higher return.

## Historical Readiness Screens

| Screen | Result |
|---|---|
| Allocation constraints | pass |
| Modeled costs below daily momentum | pass |
| Total turnover `<= 3.0x` | pass (`2.33x`) |
| Turnover reduction vs daily momentum `>= 70%` | pass (`97.3%`) |
| Sharpe `>=` monthly passive Sharpe `- 0.10` | pass |
| `|candidate DD| <= 0.8 * |passive DD|` | pass |
| Diagnostic interval returns positive | pass |
| Promote beyond research | **false** |
| Ready for forward shadow | **true** |

## What Was Pruned

- binary-trend ablations removed from the default research package;
- QQQ/IWM default comparators removed;
- misleading `inverse_volatility_monthly` candidate label replaced by `diversified_risk_v2_1`;
- promotion assessment now scores the monthly candidate against monthly controls;
- weekly path demoted from default to sensitivity sibling.

## Evidence Limits

One historical sample, IEX single-exchange feed, 2026-selected universe, zero cash yield, and
same-sample selection of the monthly default. No live fills. Forward evidence is required before any
paper-path design review.
