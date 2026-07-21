# Strategy V2.0 Plan

**Status:** design candidate, research-only
**Frozen on:** 2026-07-20
**Safety boundary:** paper environment, dry-run only, no broker submission
**Primary objective:** improve diversification and risk-adjusted robustness while materially reducing
turnover; absolute return maximization is not the sole acceptance criterion

## Scope Decision

V2.0 will implement one small, auditable research strategy: weekly long-only diversified trend across
typed US equity and listed ETF sleeves available through the current Alpaca Basic data entitlement.
It will not reuse the legacy HMM, Markowitz, pair, fundamental, or option paths because those paths do
not satisfy the current point-in-time data contract.

V2.0 is not authorized for paper planning or execution until its action semantics, strategy identity,
and turnover controls also reach the `ResearchPlan` domain. The first implementation is deliberately
limited to the event backtester and backtest CLI.

## Non-Negotiable Invariants

1. Every decision is explicitly `HOLD` or `REBALANCE`; an empty rebalance target means deliberate
   liquidation, never warm-up or "do nothing".
2. A strategy sees bars available through D-1 only. It cannot observe D-open before targeting trades
   executed at that same open.
3. The first XNYS session of each `(ISO year, ISO week)` is the only scheduled rebalance; holidays must
   not skip the week. All other sessions are explicit holds with zero trades. Metrics are sliced from
   a continuously running curve, so a midweek reporting boundary never bootstraps a new rebalance.
4. The fixed universe, roles, sleeves, selection date, parameters, and strategy implementation identity
   are hashable and reported with every research run.
5. Maximum gross is 60%; maximum single-name weight is 20%; weights are finite, non-negative, and do
   not silently exceed a sleeve budget.
6. Missing or incomplete fixed-universe data fails closed. Warm-up is explicit and cannot liquidate an
   existing portfolio.
7. All results use the existing 5 bps slippage and `$0.005/share`, `$1 minimum` commission model, with
   zero-cost sensitivity reported separately. Residual cash earns 0%.
8. No order client, option trading client, or broker submission path may be imported by the V2 strategy.

## Typed Universe

The V2.0 registry distinguishes two roles. Roles are not interchangeable and benchmark-only assets never
receive target weights.

### Research Trading Universe

| Sleeve | Symbols | Budget at normal risk |
|---|---|---:|
| Growth/platform | AAPL, MSFT, NVDA, GOOGL, AMZN, META, TSLA | 15% |
| Financial/insurance | XLF, KIE | 7% |
| Industrial/manufacturing/engineering | XLI | 8% |
| Chemicals/materials/resources | XLB | 6% |
| Energy | XLE | 5% |
| Defensive/health | XLV, XLP, XLU | 5% |
| Real assets | GLD, PDBC | 7% |
| Rates/credit | SHY, IEF, TLT, LQD, HYG | 7% |

The normal sleeve budgets sum to the 60% gross limit. A sleeve with no positive trend leaves its budget
in cash; it is not redistributed into a different economic risk. Within each active sleeve, inverse
63-session realized volatility allocates risk with a volatility floor and the global 20% name cap.

The industry ETFs are intentional. They provide liquid, transparent exposure to finance, insurance,
industrial manufacturing and engineering, chemicals and materials, energy and defensive industries
without pretending that a 2026-selected list of individual survivors is point-in-time stock selection.

### Benchmark Roles

- `SPY`, `QQQ`, and `IWM` are benchmark-only. SPY also supplies the lagged market-risk state.
- The frozen registry contains 22 tradable and three benchmark-only symbols. All 25 were active,
  tradable, and fractionable when checked and have a complete IEX cross-section from 2022-01-03 through
  2026-07-20.
- `UVXY` is excluded from V2.0. It is not VIX, is leveraged, has roll and compounding decay, and is
  deferred to the V2.1 volatility research line rather than being conditionally selected after a data
  check.

## Signal And Allocation

On a scheduled rebalance, each tradable asset receives a composite trend score:

```text
trend = 0.5 * return_63_sessions + 0.5 * return_126_sessions
```

Only strictly positive scores are eligible. Position sizing does not multiply by the score magnitude;
it uses inverse 63-session realized volatility within the asset's sleeve. This separates trend
selection from risk allocation and avoids making a noisy return estimate control both direction and
size.

Both trend inputs are simple close-to-close total price returns on `ALL`-adjusted Alpaca bars. Realized
volatility is the sample standard deviation (`ddof=1`) of simple daily close returns, annualized by
`sqrt(252)`. The allocation window is 63 sessions, the risk-state window is 20 sessions, and volatility
used for sizing is floored at 5% annualized. A true zero-volatility series uses that floor; missing or
non-finite values fail. No price or return is interpolated.

The normal risk state requires lagged SPY 126-session return to be positive and lagged 20-session
annualized volatility not to exceed 30%. Otherwise every sleeve budget is multiplied by 0.5, so the
maximum requested gross falls from 60% to 30%. This is a simple, inspectable defense, not a fitted
regime model.

No-trade bands are deferred. A band based on D-open drift would create a same-price observation and
execution contradiction in the current clock. Weekly HOLD already attacks the dominant turnover
failure without adding that ambiguity.

## Decision Contract

The research backtester will pass an immutable context containing:

- D-1-visible history;
- D-1 decision session;
- D execution session.

The strategy returns an immutable decision with `action`, `reason_codes`, optional target weights,
and the strategy fingerprint. The backtest result retains the action for every execution session.
Legacy dictionaries are not accepted by the new contract. Legacy warm-up exceptions may be adapted
only at the old strategy wrapper boundary and are recorded as explicit holds.

The runner independently recomputes the expected fingerprint from the immutable strategy spec,
universe registry, and SHA-256 of the source containing the strategy and its allocator helpers. A
decision carrying a different value is rejected. The backtest-engine digest is recorded separately. A
verified catalog manifest, canonical bar digest, Parquet digest, dataset, and data version are recorded
with the research result; the V2 CLI does not accept an arbitrary CSV path.

The `ResearchPlan` and dry-run domain currently interpret empty targets as liquidation and do not bind
strategy parameters to plan identity. Therefore `diversified-trend-v2` will be exposed only by a
verified-catalog `quant backtest-v2` command in this loop. Adding it to `plan` or `dry-run` is a
separate gated change.

## Evaluation Contract

Alpaca IEX returned a complete frozen 25-symbol cross-section for the selected trading and benchmark
universe from 2022-01-03 onward. This gives the strategy at least 126 sessions of warm-up before the
three-year comparison interval without filling missing bars.

The selected universe and current design were informed by results through 2026-07-20, so no historical
subperiod may honestly be called untouched out-of-sample. Evaluation will instead use:

- anchored subperiod reporting, with parameters fixed before the run;
- post-warm-up 2022-2023, 2024, and 2025-2026 historical diagnostic views, none labeled out-of-sample;
- one-month, six-month, and three-year continuity windows matching the existing report;
- regime, drawdown, turnover, exposure, cost, and per-sleeve contribution diagnostics;
- cadence and lookback sensitivity reported as sensitivity, not winner selection;
- a forward shadow record beginning after the 2026-07-20 universe freeze for genuine future evidence.

## Ablations

The report must keep every fixed ablation, not only the best result:

1. current seven-name daily equal-weight;
2. current 20-session daily momentum;
3. diversified sleeve allocation without trend, weekly; this is the frozen diversified passive
   comparator and uses the same costs, cash rule, sleeve budgets, and weekly target reset as V2.0;
4. diversified sleeve allocation with inverse volatility, weekly;
5. diversified 63/126 trend with equal weights inside sleeves, weekly;
6. combined V2.0 trend plus inverse volatility and lagged risk state;
7. matched SPY with a 60% weekly target reset through the same cost engine.

## Merge Gates

Engineering gates:

- explicit HOLD and explicit empty REBALANCE have opposite, tested effects;
- a holiday-shortened week and an ISO-year boundary still rebalance exactly once;
- changing D-open prices cannot change the decision produced from D-1 context;
- strategy and universe fingerprints change when any material parameter or membership changes;
- zero/near-zero volatility uses the frozen floor; all-negative trend deliberately rebalances to cash;
  missing symbols, non-finite values, and infeasible caps fail deterministically;
- 126-session return requires exactly 127 close observations and holds during shorter warm-up;
- metric windows are cut from one continuously running curve and never restart on a slice boundary;
- `plan` and `dry-run` reject `diversified-trend-v2`, and the submission guard still finds no order path;
- focused tests, full tests, Ruff, MyPy, package build, dependency audit, and submission guard pass.
- CI-equivalent coverage remains at least 90%, with V2 decision, allocation, and failure branches tested.

Research gates:

- three-year turnover is at least 70% below the current `87.72x` daily momentum path and modeled costs
  are lower; missing this gate blocks promotion but not publication of the negative result;
- no sleeve or name violates its declared budget;
- budget gross, trend-eligible gross, risk-state gross, target gross, and post-cost realized gross are
  reported separately; every target-gross shortfall has a named risk-state or inactive-sleeve reason;
- performance is reported net and zero-cost, by subperiod and regime, with benchmark-relative drawdown;
- a performance failure does not block truthful completion of the research loop; it blocks promotion.

## Deferred Work

- V2.1 option research: Alpaca history starts only in 2024-02 under the current surface, Indicative is
  not full OPRA, and the repository lacks point-in-time chains, expiry/roll, exercise, Greeks history,
  spread, and assignment models.
- Native VIX, futures, and cash bonds: current stock reader cannot provide these instruments. UVXY,
  commodity ETFs, and bond ETFs are proxies only; UVXY itself is deferred from the V2.0 registry.
- Plan/dry-run promotion: add action semantics and strategy/universe identity to domain models before
  any paper planning surface can select V2.0.
- Point-in-time membership: preserve the 2026-07-20 registry and accumulate forward evidence; do not
  relabel the historical replay as survivorship-free.
