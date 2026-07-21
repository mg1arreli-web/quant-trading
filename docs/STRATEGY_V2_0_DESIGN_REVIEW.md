# Strategy V2.0 Independent Design Review

**Reviewed:** 2026-07-20
**Artifact:** `docs/STRATEGY_V2_0_PLAN.md`
**Verdict:** passed after revision; no P0 or unresolved P1 findings

## Findings And Resolutions

| Severity | Finding | Resolution |
|---|---|---|
| P1 | HOLD and empty-target liquidation were indistinguishable in the existing backtester and paper domain. | V2 defines explicit immutable HOLD/REBALANCE decisions and remains backtest-only until the paper domain carries the same action. |
| P1 | Strategy identity could be a self-declared string and omitted material parameters. | The spec freezes return, volatility, floor, cadence, budget and risk-state parameters; the runner recomputes the fingerprint from canonical spec, universe and implementation SHA-256. |
| P1 | The proposed 42-symbol universe had only three years of complete IEX data and could not support the claimed long development range. | The universe was reduced to 22 tradable leaders/industry/macro ETFs plus three benchmarks, with a verified complete cross-section from 2022-01-03. |
| P1 | Zero-volatility and all-negative-trend behavior contradicted the merge gates. | Zero volatility uses the frozen 5% floor; all-negative trend is an explicit rebalance to cash; only missing/non-finite/infeasible states fail. |
| P1 | UVXY membership was conditional on a later data check and it affected neither signal nor weights. | UVXY was removed from the frozen V2.0 registry and deferred to V2.1. |
| P2 | Weekly logic could break across an ISO year or a holiday week. | Cadence compares `(ISO year, ISO week)` and tests both boundaries. |
| P2 | A reporting slice could accidentally trigger a new midweek portfolio. | All windows are cut from one continuous full-history replay; no slice restarts strategy state. |
| P2 | Comparators and turnover acceptance were underspecified. | The passive sleeve and weekly-reset 60% SPY comparators use the same engine and costs; promotion requires at least 70% turnover reduction versus 87.72x. |
| P2 | Gross shortfall mixed target behavior with post-cost execution drift. | Reports separately retain budget, eligible, risk-state, target and realized gross. |

## Implementation Boundary

The approved slice may edit the research backtester, add the typed universe and V2 strategy, add a
verified-catalog `backtest-v2` command, and add adversarial tests. It may not add V2 to `plan` or
`dry-run`, change the paper-only safety invariant, introduce option/VIX trading, interpolate missing
market data, or claim historical subperiods are untouched out-of-sample.
