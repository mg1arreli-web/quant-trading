# Strategy V2.0 Iteration 3 Retrospective

**Decision:** Iteration 3 is complete. Monthly cadence is retained only as an independent frozen
forward-shadow sensitivity. The weekly `diversified-risk-v2` remains the default research candidate;
neither path is approved for `plan`, `dry-run`, order submission, production capital, or an alpha
claim. The project loop stops after this iteration by user direction.

## Intended Versus Actual

The intended change was a narrow weekly-versus-monthly cadence sensitivity motivated by measured
minimum-commission and reallocation drag. The universe, D-1 clock, next-open execution, factor
definitions, risk state, exposure caps, data, cost model, and bootstrap method remained fixed.

The monthly path returned `+1.29%` over one month, `+2.93%` over six months, and `+28.49%` over three
years. Three-year Sharpe was `1.48`, maximum drawdown `-5.76%`, turnover `2.33x`, and modeled costs
`$940.23`. Relative to weekly, the net result was `+3.31pp`, but the zero-cost difference was only
about `+0.41pp`. About `2.91pp`, or 88% of the observed gap, is associated with lower modeled cost
drag. This is an approximate path attribution, not evidence of monthly timing alpha.

Monthly still lost `6.48pp` to matched passive, `2.97pp` to matched fixed-57% inverse volatility, and
`9.47pp` to monthly 60% SPY. Every paired bootstrap interval crossed zero. The actual result therefore
supports a cheaper risk-control implementation, not promotion.

## Findings Closed

1. Cadence is now a typed spec value bound into the strategy fingerprint and per-decision evidence.
   Calendar-month and ISO-week boundaries are validated independently, including year-end cases.
2. Warm-up may only HOLD. Forged warm-up REBALANCE and forged cadence reasons fail closed.
3. The research runner and `backtest-v2` CLI both reconcile every decision against its actual D-1 and
   execution sessions. Monthly relative metrics use a monthly SPY path.
4. The first clean staged-source test passed all tests but missed the 90% coverage gate at `89.94%`.
   An end-to-end CLI regression using a full two-session, 25-symbol verified catalog raised the clean
   snapshot to `90.80%`.
5. An Iteration 3 replay accidentally overwrote the ignored Iteration 2 artifact path. The original
   artifact was exactly regenerated from reachable pushed commit `e74bd62`, restoring SHA-256
   `a6e5c6bcd8a3e748b09ef3509052f7b95d17d1d5d27369e891a4f9454700b9e6`. Iteration 3 remains at its
   separate path with SHA-256 `6d116354ff45f0050f77bbac1488367cd416abf5e5b1b3b669682a279d312197`.
6. Review corrected an overbroad byte-equivalence claim. Weekly performance, diagnostics,
   uncertainty, regime decomposition, and promotion assessment are unchanged; identity and evidence
   records changed intentionally to bind `rebalance_cadence=weekly`.
7. The README replay uses a dedicated new `QUANT_DB_PATH`. The stale default ledger continues to fail
   closed instead of receiving an implicit migration.

## Final Evidence

- Clean staged-source snapshot: `242 passed`, source coverage `90.80%` with a 90% minimum.
- Integrated working tree: `254 passed`, source coverage `90.58%` with unrelated V1.3/web changes
  present but excluded from this iteration's commit.
- Ruff, strict MyPy, `uv lock --check`, no-order-submission guard, `pip-audit`, and patch integrity
  passed.
- The integrated wheel build and isolated CLI/loopback HTTP smoke passed.
- The clean staged-source replay reproduced artifact SHA-256 `6d116354...`.
- A fresh-ledger `backtest-v2` CLI replay passed with the expected catalog, source, strategy, and
  universe fingerprints.
- Independent final review found no unresolved P0, P1, or P2 issues.
- The local ignored evidence ledger is `.agent-loop/evidence-v2-strategy-2026-07-20.json`.

Alpaca access remained read-only. No order, paper order, paid-data purchase, VPS workload, production
deployment, or real-capital action was attempted.

## Deferred Work

No further iteration is started in this run. A future authorized loop should begin by freezing a
typed, role-separated universe expansion with point-in-time membership and liquidity rules. Alpha
equities, macro ETF proxies, volatility signals, and benchmarks should not share one ranker. Native
options, VIX, futures, or cash bonds require separate historical availability, contract lifecycle,
spread/fill, and corporate-action models before any performance comparison.
