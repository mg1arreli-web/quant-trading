# Strategy V2.0 Iteration 2 Results

**Decision:** engineering replay passed; `diversified-risk-v2` is eligible only for frozen forward
shadow comparison. It is not validated alpha, not promoted to `plan` or `dry-run`, and cannot submit
orders.

## Reproducible Evidence

- Artifact: `data/strategy-v2-research-iteration-2-final.json`
- Artifact SHA-256: `a6e5c6bcd8a3e748b09ef3509052f7b95d17d1d5d27369e891a4f9454700b9e6`
- Research runner SHA-256: `8a174e31851e7e0869b3c821df0b5005383335f650ba48c48c6e8baca4a4f0ad`
- Backtest engine SHA-256: `2cf906b1f0ebba34c585d16133751a78e86525031e0e872ba9524eb0896e6596`
- Strategy implementation SHA-256: `9514b782f5ac2febb94e2320555b2ebc1bc0fd0787c2e54f97d2d247ba96e19d`
- Benchmark implementation SHA-256: `82ad02a93b7145dfa73f153b9bca827c1937d2abe643beb79c2894c9d7999313`
- Catalog canonical SHA-256: `92fa133e678299d7de8f286310d8aeddcc5a312322195ac3131bd7041a95d46d`
- Catalog Parquet SHA-256: `2d3986c7190023409239f24355f4c451d5ac7e5b92c1b62f835f38419345adb3`
- Catalog: 28,475 rows, 25 symbols, 1,139 XNYS sessions, 2022-01-03 through 2026-07-20
- Clock: D-1 close information, next XNYS open execution
- Costs: 5 bps slippage, `$0.005/share`, `$1` minimum, zero cash return
- Bootstrap: paired 20-session circular blocks, 10,000 draws, seed `20260720`

The iteration-1 JSON files retain historical process evidence but their source hashes are stale. They
must not be cited as current reproducible results.

## Multi-Horizon Result

| Window | Sessions | Net return | Sharpe | Max drawdown | Turnover | Costs |
|---|---:|---:|---:|---:|---:|---:|
| One month | 20 | +1.17% | 3.81 | -0.80% | 0.09x | $115.91 |
| Six months | 125 | +3.33% | 1.28 | -2.89% | 1.05x | $665.00 |
| Three years | 752 | +25.18% | 1.33 | -6.18% | 4.63x | $3,737.88 |

The one-month Sharpe is based on only 20 sessions and is not stable evidence. The three-year window
starts on 2023-07-20 and uses 2023-07-19 as its base close; the corrected six-month and three-year
counts are 125 and 752.

## Three-Year Comparators

| Path | Net return | Sharpe | Max drawdown | Turnover | Average gross |
|---|---:|---:|---:|---:|---:|
| Diversified passive weekly | +33.64% | 1.38 | -9.01% | 1.83x | 60.06% |
| Inverse volatility, 60% | +31.26% | 1.35 | -8.79% | 2.50x | 60.05% |
| Inverse volatility, fixed 57% | +29.32% | 1.35 | -8.37% | 2.38x | 57.05% |
| `diversified-risk-v2` | +25.18% | 1.33 | -6.18% | 4.63x | 57.02% |
| Rejected trend + risk state | +15.59% | 0.96 | -6.16% | 17.92x | 52.78% |
| Weekly 60% SPY | +38.28% | 1.26 | -11.52% | 0.60x | 60.05% |

The risk candidate buys a materially smaller drawdown with lower exposure, lower return, and higher
turnover. It is not a free risk-adjusted improvement. The fixed-57% comparator is the relevant control:
the candidate lost 4.15 percentage points of total return relative to it, while reducing maximum
drawdown by 2.19 percentage points.

Paired block-bootstrap intervals for candidate minus comparator total return were:

| Comparator | Observed difference | 95% interval | Probability above zero |
|---|---:|---:|---:|
| Diversified passive | -8.46pp | [-19.05pp, -0.85pp] | 1.27% |
| Fixed-57% inverse volatility | -4.15pp | [-12.36pp, +2.06pp] | 10.95% |
| 60% inverse volatility | -6.09pp | [-15.50pp, +0.81pp] | 4.64% |
| 60% SPY | -13.11pp | [-39.00pp, +5.32pp] | 9.36% |

The fixed-exposure and inverse-volatility intervals cross zero. There is no stable historical evidence
that the SPY state rule adds timing value. Against the passive sleeve path, the candidate's return
shortfall is materially negative in this resampling exercise.

## Weak-Period Attribution

- From 2024-12-18 through 2025-04-30, the candidate returned -2.27% with a -6.18% maximum drawdown.
  Growth contributed -2.85pp; TSLA was the worst single name at -0.53pp. Real assets added +0.68pp.
- During the 2025-04 momentum reversal window, the candidate returned -0.57%. Energy contributed
  -0.35pp; GLD added +0.11pp.
- From 2026-05-28 through 2026-06-25, the candidate returned -1.82% with Sharpe -3.61. Growth
  contributed -1.99pp; AMZN was the worst single name at -0.41pp. Industrials added +0.46pp.
- Across the 76 sessions labeled risk-off inside the same three-year window, the candidate returned
  +5.43% versus +9.97% for fixed-57% inverse volatility, a -4.54pp difference. The rule often stayed
  defensive through rebounds.

The dominant weakness is still concentrated growth exposure, followed by a coarse market-wide state
rule that cannot distinguish growth stress from broad-market stress. Binary trend gating is not a fix:
it reduced three-year return to +15.59% and increased turnover to 17.92x.

## Cost And Evidence Findings

The candidate's zero-cost three-year return was +29.06%, versus +25.18% net. Its 211 scheduled
rebalances and per-name minimum commissions make cadence a meaningful design variable even though
turnover is far below daily momentum. Every post-warm-up scheduled decision now persists 63/126
returns, 63-session allocation volatility, SPY risk inputs, risk scale, target gross, and weights.
Per-symbol contributions reconstruct every daily portfolio change within a sub-cent numerical
tolerance.

## Disposition

The same-sample screens pass and permit a frozen forward-shadow comparison only. The strategy remains
research-only because:

1. it was selected after observing the same historical ablations;
2. the risk-timing hypothesis is not established against matched exposure;
3. static 2026 membership creates selection and survivorship bias;
4. IEX is not SIP and modeled daily-bar fills are not account fills;
5. the strategy still trails the diversified passive and SPY comparators in terminal wealth.

Iteration 3 may evaluate cadence as a declared sensitivity because minimum commissions are now a
measured weakness. It must retain every cadence result and cannot relabel a historical winner as
out-of-sample evidence.

## Research Decision For Iteration 3

Bernardi, Bianchi and Bianco, *Smoothing volatility targeting*, arXiv `2212.07288v1`, reports that
unsmoothed volatility targeting can create extreme leverage and turnover and that transaction costs
materially change the risk-adjusted result. This supports pre-registering slower or smoother risk
adjustment as a sensitivity. It does not justify importing the paper's variational-Bayes stochastic
volatility model into this strategy: that would add a large estimation surface before the simpler
cadence hypothesis has been tested.
