# Strategy V2.0 Iteration 2 Plan

**Status:** implemented for research and forward-shadow evaluation only
**Parent design:** `docs/STRATEGY_V2_0_PLAN.md`
**Reason:** iteration 1 proved that binary trend eligibility harms return, Sharpe and turnover

## Changed Decision

The promoted candidate is renamed `diversified-risk-v2`. Its target allocation is:

1. first XNYS session of each `(ISO year, ISO week)`;
2. fixed 25-symbol registry and fixed sleeve budgets from the parent design;
3. inverse 63-session annualized volatility within each sleeve, with the existing 5% floor;
4. full 60% sleeve budget when lagged SPY 126-session return is positive and lagged 20-session
   annualized volatility is at most 30%; otherwise 30%;
5. 0% cash return and the same modeled costs;
6. explicit HOLD on non-rebalance sessions.

All tradable sleeve members remain eligible. The 63- and 126-session returns are retained as shadow
factor values for every scheduled decision but do not change target weights. The implementation must
not add a tuned trend threshold, a no-trade band, or an asset-selection branch in this iteration.

## Identity And Compatibility

- Rename the canonical spec and implementation to diversified allocation/risk terminology; the
  strategy ID becomes `diversified-risk-v2`.
- `use_trend=False`, inverse volatility, and the risk state are the immutable defaults included in the
  fingerprint.
- Preserve explicit decision semantics and the verified-catalog-only `backtest-v2` surface.
- Persist shadow 63/126 returns, allocation volatility, SPY risk inputs, risk scale and target gross in
  the decision evidence without exposing them to `plan` or `dry-run`.
- Keep binary trend variants only in the research runner as named rejected ablations.

## Acceptance Gates

Using the frozen catalog and three-year boundary, the candidate must:

- keep maximum drawdown at least 20% smaller than diversified passive sleeves;
- keep Sharpe within 0.10 of diversified passive sleeves;
- limit turnover to at most `6.0x` and remain at least 70% below old daily momentum;
- have positive net return in the 2022-2023, 2024, and 2025-2026 diagnostic views;
- preserve all engineering, safety, catalog, fingerprint and 90% coverage gates from the parent design;
- be reported as historically selected and not untouched out-of-sample.

Meeting these gates makes V2 ready for forward shadow evaluation, not for order submission.

The formulas are interpreted literally as:

- `abs(candidate_dd) <= 0.8 * abs(passive_dd)`;
- `candidate_sharpe >= passive_sharpe - 0.10`;
- `candidate_turnover <= 6.0x`.

These are same-sample historical screens, not validation. The forward minimum observation and reset
conditions are frozen in `docs/STRATEGY_V2_0_FORWARD_SHADOW_PROTOCOL.md`.

## Next Research Boundary

Iteration 3 may pre-register weekly versus monthly rebalance cadence and a slower risk-adjustment
sensitivity. The motivation is the measured effect of 211 scheduled rebalances and the turnover-cost
mechanism documented in Bernardi, Bianchi and Bianco, *Smoothing volatility targeting*, arXiv
`2212.07288v1`. The paper's variational-Bayes model is out of scope; this project must test the simple,
auditable cadence change before adding a new latent-state estimator.
