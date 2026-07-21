# Strategy V2.1 Retrospective

**Date:** 2026-07-21  
**Decision:** freeze pruned monthly diversified-risk candidate as V2.1 research default; authorize only
forward shadow, not paper or live paths.

## Intended Versus Actual Loop

| Stage | Intended | Actual |
|---|---|---|
| Merge | Fast-forward V2.0 onto local `main` | Done (`956611d` → `2fd58c9`); remote push deferred |
| Review | Independent review of V2.0 evidence and code | Found naming/promotion mismatch and prune targets |
| Backtest | Reproduce V2.0 baseline | Bit-identical to Iteration 3 artifact SHA `6d116354...` |
| Debug | Identify audit and gate bugs | Monthly risk path misnamed; promotion keyed off weekly |
| Plan | Pruned V2.1 design | Monthly default, clear ids, matched monthly screens |
| Implement | Smallest coherent freeze | Defaults, runner package, CLI identity, tests, docs |
| Validate | Full quality gates + V2.1 replay | 199 tests / 90.75% coverage; research artifact written |
| Retrospect | Record limits and next gate | This document |

Unrelated V1.3 web-control-plane work remained stashed as
`wip-v1.3-web-control-plane-before-v2-main-merge` and was not mixed into V2.1.

## What Worked

- Reproducing the frozen V2.0 artifact first prevented silent research drift.
- Pruning reduced package noise (no trend ablations, no QQQ/IWM) without deleting unit-testable trend
  code paths.
- Binding promotion screens to the monthly candidate closed the weekly/monthly audit hole.

## What Remains Weak

- Same-sample selection: monthly became default after Iteration 3 looked better on costs/return.
- Risk state still loses return to passive and fixed-57% controls; only drawdown is clearly better.
- Monthly cadence can stay stale through fast stress windows.
- Bootstrap intervals still cross zero for active return claims.

## Next Gated Stage

1. Run the V2.1 forward-shadow protocol after the minimum observation window.
2. Keep V1.3 web work on a separate branch/stash; do not couple UI work to strategy identity changes.
3. Do not open plan/dry-run for V2.1 until forward screens pass and a separate execution-boundary review
   is complete.

## Quality Gates Snapshot

- `199 passed`, source coverage `90.75%` with a `90%` minimum.
- Ruff and strict MyPy production checks passed after the V2.1 edit set.
- No-order-submission guard passed.
- Research artifact: `data/strategy-v2-research-v2-1.json`.
- Local evidence ledger: `.agent-loop/evidence-v2-1-2026-07-21.json`.
