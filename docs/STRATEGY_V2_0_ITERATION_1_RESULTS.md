# Strategy V2.0 Iteration 1 Results

**Run:** 2026-07-20
**Decision:** binary trend allocation rejected; do not promote iteration 1
**Artifact:** `data/strategy-v2-research-iteration-1-isolation.json`
**Artifact SHA-256:** `86ee046a14ac8207deb608e86c299ccf6f2d67a84b7bdbdeab6b4b50c0ffb488`

## Three-Year Isolation

All paths use the same verified 25-symbol Alpaca IEX/ALL catalog, D-1/next-open clock, weekly cadence,
60% maximum gross, 5 bps slippage and commission model. Metrics cover the continuous curve after the
2023-07-20 boundary through 2026-07-20.

| Path | Return | Sharpe | Max drawdown | Turnover | Costs |
|---|---:|---:|---:|---:|---:|
| Diversified passive sleeves | +34.12% | 1.40 | -9.01% | 1.83x | $3,572.99 |
| + inverse volatility | +31.60% | 1.37 | -8.79% | 2.50x | $3,612.88 |
| + inverse volatility + risk state | +25.50% | 1.35 | **-6.18%** | 4.63x | $3,737.88 |
| Binary trend + equal weight | +19.11% | 1.07 | -7.71% | 18.41x | $3,897.30 |
| Binary trend + inverse volatility | +17.63% | 1.04 | -7.35% | 18.18x | $3,864.24 |
| Iteration 1 full V2 | +16.05% | 0.99 | **-6.16%** | 17.92x | $3,847.24 |
| Iteration 1, zero cost | +19.95% | 1.20 | -5.83% | 17.92x | $0 |
| Weekly 60% SPY | +38.79% | 1.27 | -11.52% | 0.60x | $192.30 |

## Attribution Of The Design Failure

The binary 63/126 positive-trend eligibility rule is the failed component. Adding it to inverse
volatility without the risk state reduced return by `13.97pp`, reduced Sharpe by `0.32`, and multiplied
turnover by 7.3. Adding the risk state afterward cut drawdown by another `1.19pp`, but could not repair
the lost return or turnover.

The risk state is independently useful for the stated objective. Applied to inverse volatility without
the trend gate, it reduced maximum drawdown from `-8.79%` to `-6.18%`; Sharpe moved only from 1.37 to
1.35. In the 2025-2026 stress view it improved Sharpe from 1.28 to 1.29 and cut drawdown by 2.62pp.

The full iteration still passed the predeclared turnover gate versus old daily momentum: `17.92x` is
79.6% below `87.72x`. That is not sufficient for promotion because the passive and risk-only ablations
show the trend gate adds turnover while removing risk-adjusted return.

## Decision

Iteration 2 will promote the risk-managed inverse-volatility allocation as the V2 candidate. The
63/126 trend values remain computed and recorded as shadow diagnostics, but they will not gate weights.
No alternative threshold is selected from this sample. This preserves the useful drawdown control and
avoids turning the current historical path into a parameter search.
