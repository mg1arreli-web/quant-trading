# Strategy V2.1 Independent Design Review

**Reviewed:** 2026-07-21  
**Artifact:** `docs/STRATEGY_V2_1_PLAN.md`  
**Verdict:** passed after pruning review; no unresolved P0/P1

## Challenge Questions

1. Can the pruned package reintroduce the rejected trend gate through a default or silent alias?
2. Can promotion screens mix weekly candidate metrics with monthly controls?
3. Does renaming the candidate reset the forward-shadow clock and fingerprints?
4. Does a tighter turnover screen reject the intended monthly candidate on the known sample?
5. Are rejected ablations still unit-testable without polluting the research package?

## Findings

| Severity | Finding | Resolution |
|---|---|---|
| P1 | Default research package previously labeled the monthly risk candidate as `inverse_volatility_monthly`. | Candidate identity is `diversified-risk-v2.1` / `diversified_risk_v2_1`; inv-vol without risk state is a separate named control. |
| P1 | Promotion assessment used weekly candidate vs weekly passive while cadence sensitivity used monthly. | Assessment now uses monthly candidate vs monthly passive and monthly matched controls. |
| P1 | Changing default cadence without a new strategy id would corrupt frozen V2.0 fingerprints. | Weekly freeze remains `diversified-risk-v2`; monthly default is `diversified-risk-v2.1`. |
| P2 | Weekly turnover cap of 6x was too loose for the monthly candidate. | Historical readiness uses total turnover `<= 3.0x` on the three-year window. |
| P2 | Trend ablations inflated the default report without promotion value. | Removed from default research package; `use_trend=True` remains available for unit tests. |
| P2 | QQQ/IWM comparators did not affect the V2.0/V2.1 decision and added noise. | Dropped from the default package; SPY remains the matched equity benchmark. |

## Residual Risks

- Same-sample selection bias remains: monthly became default after looking at Iteration 3.
- Risk state still trades return for drawdown versus passive and fixed-57% controls.
- Stale-allocation risk rises with monthly cadence inside fast stress windows.
- IEX single-exchange feed, zero cash yield, and 2026-selected universe limits remain unchanged.

## Implementation Boundary

Allowed: strategy default freeze, research-runner pruning/renaming, CLI identity binding, tests, docs,
and a new research artifact.  
Forbidden: paper path enablement, broker imports in strategy code, universe retuning, and alpha claims
from historical bootstrap intervals that cross zero.
