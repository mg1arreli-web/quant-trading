# Strategy V2.0 Iteration 3 Cadence Results

**Decision:** monthly cadence materially reduced turnover and modeled costs and improved the observed
three-year path relative to the weekly candidate. The paired interval still crosses zero, and the
monthly candidate trails matched passive, fixed-57%, and SPY controls in terminal return. It is not
promoted and may enter only a separate frozen forward-shadow sensitivity.

## Reproducible Evidence

- Artifact: `data/strategy-v2-research-iteration-3.json`
- Artifact SHA-256: `6d116354ff45f0050f77bbac1488367cd416abf5e5b1b3b669682a279d312197`
- Research runner SHA-256: `1a2802eba5d9e91c02a8279a95e15fc80da472081b0163feba270644b96f6c86`
- Backtest engine SHA-256: `2cf906b1f0ebba34c585d16133751a78e86525031e0e872ba9524eb0896e6596`
- Strategy implementation SHA-256: `290b5986e7728b3ae8cc933653958424f0ae36e699c873f2b1ace0cc6bcb5127`
- Benchmark implementation SHA-256: `82ad02a93b7145dfa73f153b9bca827c1937d2abe643beb79c2894c9d7999313`
- Catalog canonical SHA-256: `92fa133e678299d7de8f286310d8aeddcc5a312322195ac3131bd7041a95d46d`
- Catalog Parquet SHA-256: `2d3986c7190023409239f24355f4c451d5ac7e5b92c1b62f835f38419345adb3`
- Catalog: 28,475 rows, 25 symbols, 1,139 XNYS sessions, 2022-01-03 through 2026-07-20.
- Clock and costs: D-1 to next XNYS open, 5 bps slippage, `$0.005/share`, `$1` minimum,
  zero cash return.

The frozen Iteration 2 artifact remains at its original SHA-256
`a6e5c6bcd8a3e748b09ef3509052f7b95d17d1d5d27369e891a4f9454700b9e6`. Iteration 3 does not replace
or relabel it.

## Multi-Horizon Result

| Window | Sessions | Net return | Sharpe | Max drawdown | Turnover | Costs |
|---|---:|---:|---:|---:|---:|---:|
| One month | 20 | +1.29% | 4.32 | -0.68% | 0.05x | $25.14 |
| Six months | 125 | +2.93% | 1.11 | -3.05% | 0.79x | $185.92 |
| Three years | 752 | +28.49% | 1.48 | -5.76% | 2.33x | $940.23 |

The one-month Sharpe is based on 20 sessions and has no standalone evidentiary weight. Over six
months the monthly path trailed weekly by `0.41pp`; slower trading is not uniformly better over every
window.

## Three-Year Matched Controls

| Path | Net return | Sharpe | Max drawdown | Turnover | Costs |
|---|---:|---:|---:|---:|---:|
| Monthly diversified passive | +34.97% | 1.44 | -8.96% | 0.82x | $845.23 |
| Monthly inverse volatility, fixed 57% | +31.46% | 1.45 | -8.25% | 1.28x | $871.98 |
| Monthly inverse volatility + risk state | +28.49% | 1.48 | -5.76% | 2.33x | $940.23 |
| Weekly `diversified-risk-v2` | +25.18% | 1.33 | -6.18% | 4.63x | $3,737.88 |
| Monthly 60% SPY | +37.96% | 1.26 | -11.53% | 0.27x | $52.11 |

Relative to weekly, monthly cadence gained `3.31pp`, reduced turnover by about `49.7%`, reduced
modeled costs by about `74.8%`, and cut scheduled rebalances from 211 to 48. The zero-cost monthly
path returned `+29.47%`, so the modeled three-year cost drag was about `0.98pp`.

The weekly zero-cost path returned `+29.06%`, only about `0.41pp` below the monthly zero-cost path.
The reduction in modeled cost drag is about `2.91pp`, or roughly 88% of the observed `3.31pp` net
cadence gap. This is an approximate attribution, not an additive causal proof, because costs also
perturb subsequent holdings and compounding. The evidence primarily supports cost control, not a
monthly timing signal.

Relative to matched monthly controls, the candidate lost `6.48pp` to passive, `2.97pp` to fixed-57%,
and `9.47pp` to SPY. Its lower drawdown is therefore a risk-control trade, not evidence of superior
timing or security selection.

## Paired Uncertainty

| Comparison, monthly candidate minus control | Observed | 95% interval | Probability above zero |
|---|---:|---:|---:|
| Weekly candidate | +3.31pp | [-0.27pp, +7.39pp] | 96.26% |
| Monthly fixed-57% inverse volatility | -2.97pp | [-11.35pp, +3.64pp] | 20.25% |
| Monthly diversified passive | -6.48pp | [-17.23pp, +1.41pp] | 5.63% |

All intervals cross zero. The favorable monthly-versus-weekly point estimate is not stable enough to
declare a cadence effect, and the control comparisons do not establish risk-state timing value.

## Weak-Period Attribution

- From 2024-12-18 through 2025-04-30, monthly returned `-2.08%` with a `-5.76%` drawdown. Growth
  contributed `-2.94pp`; TSLA, AMZN, MSFT, AAPL, and GOOGL each detracted roughly `0.46pp` to
  `0.54pp`. Real assets added `+0.74pp`.
- During the April 2025 reversal interval, monthly returned `-0.82%`. Energy contributed `-0.36pp`,
  financials `-0.14pp`, and materials `-0.08pp`; GLD partially offset the loss. The path made no
  scheduled trade inside this 20-session interval, exposing the stale-allocation cost of monthly
  cadence.
- From 2026-05-28 through 2026-06-25, monthly returned `-1.65%`. Growth contributed `-1.91pp` and real
  assets `-0.62pp`; industrials and financials added `+0.48pp` and `+0.33pp`.
- Over 2022-07-06 through 2023-12-29, monthly returned `+10.61%` versus weekly `+11.02%` and had a
  deeper `-5.01%` drawdown versus `-4.66%`. Slower cadence did not dominate the earlier regime.

## Strategy Weaknesses

1. The growth sleeve remains the dominant source of both return and concentrated loss. Sleeve budgets
   diversify labels, but seven correlated mega-cap names can still move together.
2. The SPY risk-state scale is market-wide and coarse. It cannot distinguish a growth-specific shock,
   an energy reversal, or a commodity drawdown, and matched controls still do not establish timing
   value.
3. Monthly cadence trades execution cost for stale weights. The April 2025 interval shows that the
   strategy can hold through a fast reversal without adapting.
4. Inverse-volatility weights use recent realized risk, so they can increase exposure after calm
   periods and respond late after abrupt correlation or volatility changes.
5. The universe is a static 2026 selection. It remains exposed to survivorship and hindsight bias;
   adding more current winners would not solve that problem.
6. IEX/ALL daily bars and modeled next-open fills are not SIP data, historical chains, or account-fill
   evidence. Options, direct VIX, futures, and bonds are not represented by instrument-specific
   execution models.

## Disposition

Monthly cadence is retained as an independent forward-shadow sensitivity, not as the new default. The
weekly performance, diagnostics, uncertainty, regime decomposition, and Iteration 2 promotion
assessment are unchanged. Its fingerprint and factor-evidence records changed intentionally so the
canonical identity binds `rebalance_cadence=weekly`; the full strategy subtree is therefore not
byte-equivalent to Iteration 2. The next research iteration should freeze a typed, role-separated
universe expansion and point-in-time membership method before replay. It must keep alpha equities,
macro proxies, volatility signals, and benchmarks out of one undifferentiated ranker.
