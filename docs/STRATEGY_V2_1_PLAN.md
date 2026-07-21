# Strategy V2.1 Plan

**Date:** 2026-07-21  
**Branch:** `codex/strategy-v2.1` (from local `main` after V2.0 fast-forward)  
**Boundary:** research replay only; no `plan`, `dry-run`, paper submission, or broker orders

## Why V2.1 Exists

V2.0 closed three historical iterations:

1. binary 63/126 trend eligibility failed (return and turnover regression);
2. weekly inverse-volatility plus lagged SPY risk-state became the research candidate, but only for
   forward-shadow eligibility;
3. monthly cadence reduced modeled costs and turnover and improved the observed three-year path, while
   paired bootstrap intervals still crossed zero.

V2.1 is a **pruned freeze**, not a new alpha search. It re-labels the best-supported cost-aware risk
path as the default research candidate and removes rejected or misleading surfaces from the default
package.

## Prune Decisions

| Keep | Prune from default candidate / package |
|---|---|
| Inverse-volatility sleeve allocation | Binary trend as a weight gate |
| Lagged SPY risk-on / risk-off scale | QQQ/IWM comparators in the default research package |
| Frozen 25-symbol registry and sleeve budgets | Trend equal-weight / trend+inv-vol rejected ablations from default runner |
| D-1 close → next open clock and cost model | Weekly as the default cadence |
| Matched passive, fixed-57%, inv-vol-60, SPY controls | Promotion language that still keys off weekly while reporting monthly |

## Frozen Candidate

- `strategy_id`: `diversified-risk-v2.1`
- cadence: **monthly** (first session of a new calendar month rebalances; all other sessions HOLD)
- sizing: inverse 63-session realized volatility inside sleeves
- risk state: lag SPY 126-session return > 0 and 20-session vol ≤ 30%; else scale budgets by 0.5
- trend: computed as shadow evidence only (`use_trend=False`)
- gross: 60% normal / 30% risk-off; single-name cap 20%
- costs: 5 bps slippage, `$0.005/share`, `$1` minimum; cash earns 0%

The weekly V2.0 candidate remains only as `diversified_risk_v2_weekly` sensitivity under strategy id
`diversified-risk-v2`.

## Debug Findings Carried Into The Design

1. The Iteration-3 monthly candidate was economically the risk-state path but was named
   `inverse_volatility_monthly`, which audited as if risk state were off. V2.1 names the candidate
   `diversified_risk_v2_1` / `diversified-risk-v2.1`.
2. `promotion_assessment` still scored the weekly path while cadence narrative used monthly. V2.1 scores
   the monthly candidate against **monthly** passive and matched controls.
3. Module and README language still said “trend strategy” after trend rejection. V2.1 renames the surface
   to diversified risk.
4. Historical monthly candidate three-year turnover is about `2.33x` total window turnover. V2.1 readiness
   uses a `<= 3.0x` total-turnover screen for that window, not the looser weekly `6.0x` gate.

## Non-Goals

- no UVXY / VIX / options line;
- no no-trade band;
- no latent-state or fitted regime model;
- no universe re-selection from the same sample;
- no paper or live authorization.

## Merge Gates

1. focused V2 strategy / research / CLI regressions;
2. full `tests/v1` with ≥ 90% source coverage;
3. Ruff, strict MyPy, lock check, no-order-submission guard, pip-audit;
4. wheel build and isolated CLI smoke;
5. deterministic V2.1 research artifact with hashes for runner, engine, strategy, benchmarks, catalog;
6. docs: plan, design review, results, forward-shadow protocol, retrospective.

## Promotion Rule

Historical readiness may only authorize a **new V2.1 forward-shadow cohort**. It does not authorize
orders. Bootstrap intervals that cross zero remain disclosed and prevent alpha claims.
