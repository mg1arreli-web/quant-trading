# Strategy V2.0 Iteration 2 Retrospective

**Decision:** the engineering loop is complete for Iteration 2. `diversified-risk-v2` remains
research-only and may enter the frozen forward-shadow protocol, but it is not approved for `plan`,
`dry-run`, order submission, or a claim of out-of-sample alpha.

## Intended Versus Actual

- The intended change was a low-turnover diversified risk-management candidate with matched-exposure
  controls, weak-period attribution, and uncertainty intervals.
- The final replay used the frozen 25-symbol catalog, XNYS D-1 to next-open timing, 5 bps slippage,
  per-share and minimum commissions, zero cash return, and 10,000 paired 20-session circular bootstrap
  draws with seed `20260720`.
- Final artifact: `data/strategy-v2-research-iteration-2-final.json`.
- Final artifact SHA-256: `a6e5c6bcd8a3e748b09ef3509052f7b95d17d1d5d27369e891a4f9454700b9e6`.

The candidate returned `+1.17%` over one month, `+3.33%` over six months, and `+25.18%` over
three years. Three-year Sharpe was `1.33`, maximum drawdown `-6.18%`, and turnover `4.63x`. It
lost `4.15pp` to the fixed-57% inverse-volatility control; the paired bootstrap interval was
`[-12.36pp, +2.06pp]`. The result supports lower realized drawdown, not timing alpha.

## Review Findings Closed

1. The first review identified same-sample candidate selection, missing matched-exposure controls,
   incomplete factor evidence, and an off-by-one reporting window. The final artifact includes the
   fixed-57% control, per-decision evidence, per-symbol and per-sleeve attribution, corrected 752/125
   session windows, and paired uncertainty intervals.
2. The independent implementation review found that a forged decision could report `risk_on` while
   carrying contradictory SPY factors. The validator now recomputes the expected risk state from the
   evidence and rejects mismatched reason, scale, or gross limit. A regression test covers the forgery.
3. The same review found that a subclass could masquerade as the canonical strategy. The research
   runner now requires the exact `DiversifiedRiskStrategy` implementation. A regression test covers
   the subclass bypass.
4. The final review found that benchmark outputs were not source-bound. The artifact now records and
   tests `benchmark_implementation_sha256` in addition to the runner, engine, strategy, universe, and
   catalog hashes.

## Gates And Evidence

- `241 passed`, source coverage `90.19%` with a `90%` minimum.
- Ruff passed; strict MyPy passed for 29 production modules.
- `uv lock --check`, the no-order-submission scan, `pip-audit`, wheel build, and isolated loopback
  HTTP/CLI smoke passed.
- Local evidence is retained in the ignored `.agent-loop/evidence-v2-strategy-2026-07-20.json` ledger.
- Alpaca access remained read-only. No order, paper-order, paid-data, VPS, or production action was
  attempted.

## Next Gated Stage

Iteration 3 is pre-declared as a sensitivity study, not a new promotion search:

- compare weekly and monthly rebalance cadence while retaining every comparator and uncertainty result;
- test a slower or smoother risk adjustment motivated by Bernardi, Bianchi and Bianco, *Smoothing
  volatility targeting*, arXiv `2212.07288v1`;
- avoid importing a complex latent-state model until simple cadence and turnover-cost effects are
  measured;
- freeze the design and observation minimum before looking at post-2026-07-20 forward-shadow data.

The next promotion gate remains forward evidence after the frozen observation period. Historical
results, including any cadence winner, must not be relabeled as out-of-sample validation.
