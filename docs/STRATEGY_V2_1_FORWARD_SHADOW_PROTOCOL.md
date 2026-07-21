# Strategy V2.1 Forward Shadow Protocol

**Frozen after:** 2026-07-20 XNYS close  
**Cohort:** `diversified-risk-v2.1`  
**Execution boundary:** research replay only; no `plan`, `dry-run`, or broker submission

This cohort replaces the V2.0 weekly default for new forward observation. The V2.0 weekly freeze remains
valid historical evidence but is no longer the default research identity.

## Frozen Paths

Retain all four paths without winner deletion:

1. `diversified-risk-v2.1` monthly inverse-volatility + risk state;
2. diversified passive sleeves at monthly cadence;
3. inverse-volatility sleeves at fixed 57% gross and monthly cadence;
4. weekly `diversified-risk-v2` sibling for cadence sensitivity only.

Registry, sleeve budgets, cost model, D-1/next-open clock, risk-state inputs, catalog validation, and
source fingerprint contracts are frozen. Any parameter, membership, implementation, or data-policy
change starts a new labeled cohort and resets its observation clock.

## Minimum Observation

- at least 126 new XNYS sessions after 2026-07-20;
- at least 12 scheduled monthly rebalance decisions;
- at least three changes between risk-on and risk-off; if not observed by 126 sessions, extend to 252;
- complete bars for all 25 symbols with immutable canonical and Parquet hashes;
- zero allocation, contribution-reconstruction, fingerprint, or time-availability violations.

## Predeclared Evaluation

Report net return, Sharpe, maximum drawdown, total turnover, modeled costs, average gross, per-sleeve
contribution, and relative drawdown for all frozen paths. The V2.1 candidate passes the forward
comparison only if all hold after the minimum observation:

- `candidate_sharpe >= passive_sharpe - 0.10`;
- `abs(candidate_max_drawdown) <= 0.8 * abs(passive_max_drawdown)`;
- three-year-equivalent total turnover at most `3.0x` (or pro-rate by sessions for shorter windows);
- contribution reconstruction and allocation constraints have zero violations;
- the report discloses candidate return differences against passive, fixed-57%, inv-vol-60, weekly
  sibling, and SPY controls, even when negative.

Passing does not authorize orders. It only permits a separate design review of plan/dry-run identity,
portfolio-state, reconciliation, and execution boundaries. Failing retains the evidence and requires a
new cohort name for any redesign.
