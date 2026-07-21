# Strategy V2.0 Forward Shadow Protocol

**Frozen after:** 2026-07-20 XNYS close
**Execution boundary:** research replay only; no `plan`, `dry-run`, or broker submission

## Frozen Paths

Forward evidence must retain all three paths without winner deletion:

1. `diversified-risk-v2` at weekly cadence;
2. diversified passive sleeves at weekly cadence;
3. inverse-volatility sleeves at fixed 57% gross and weekly cadence.

The 25-symbol registry, sleeve budgets, cost model, D-1/next-open clock, risk-state inputs, catalog
validation, and source fingerprint contract are frozen. A parameter, membership, implementation, or
data-policy change starts a new labeled cohort and resets its observation clock.

## Minimum Observation

- At least 126 new XNYS sessions after 2026-07-20;
- at least 20 scheduled rebalance decisions;
- at least three changes between risk-on and risk-off. If this is not observed by 126 sessions, extend
  to 252 sessions rather than weakening the requirement;
- complete bars for all 25 symbols with immutable canonical and Parquet hashes;
- no allocation, contribution-reconstruction, fingerprint, or time-availability violation.

## Predeclared Evaluation

Report net return, Sharpe, maximum drawdown, turnover, modeled costs, average gross, per-sleeve
contribution, and relative drawdown for all three paths. The risk candidate passes the forward
comparison only if all of the following hold after the minimum observation:

- `candidate_sharpe >= passive_sharpe - 0.10`;
- `abs(candidate_max_drawdown) <= 0.8 * abs(passive_max_drawdown)`;
- annualized turnover is at most `2.0x`;
- contribution reconstruction and allocation constraints have zero violations;
- the report discloses candidate return differences against passive and fixed-57% comparators, even
  when negative.

Passing does not authorize orders. It permits a separate design review of the plan/dry-run identity,
portfolio-state, reconciliation, and execution boundaries. Failing retains the evidence and retires
or redesigns the risk rule under a new cohort name.
