# Strategy V3.1 audit and design

**Status:** implementation design; research-only; no order submission

**Date:** 2026-08-19
**Baseline:** `v3-audit-baseline-e1a30c9e4ef288118138a6ba`, reproduced from the
`yf-v3-38-2019-07-01-to-2026-07-31` catalog.

## Decision

V3.0 must not be promoted in its current form. Keep the causal replay engine and regime
framework, but replace the fixed equity candidate list with a point-in-time-aware dynamic
selector, make every portfolio cap hard, and make the default path independently testable
without the synthetic option overlay. Prune persistent hedge carry and excessive crisis
de-risking only after those correctness fixes are in place.

## Audit findings

| Severity | Finding | Evidence | Decision |
|---|---|---|---|
| critical | The synthetic QQQ put contributes a 1.59x equity factor and changes CAGR from 13.2% to 31.1%, but is a Black-Scholes-marked series with no option quotes, contract multiplier, executable spread, expiry settlement, or cash-funded roll ledger. | V3.0 candidate artifact and reproduced baseline | Exclude it from the default candidate and headline promotion metrics. Keep it experimental until replayed from executable option-chain data. |
| critical | The default research runner constructs the synthetic series and lets it flow through the headline equity curve, bootstrap, regime attribution, and subperiod tables. Setting a displayed put weight to zero is not a sufficient provenance boundary. | Runner dataflow inspection | The default runner must not construct, merge, or attribute the synthetic series. A separate opt-in scenario artifact must identify itself as ineligible for promotion. |
| high | The 12% single-name cap is not hard. When too few names pass the trend gate, `_cap_weights` rescales capped weights back to the full sleeve budget. The reproduced schedule breaches the cap 44 times and reaches 32%. | Deterministic schedule audit | Never rescale above capacity; leave unavailable sleeve budget in cash and test the boundary adversarially. |
| high | `min_core_names` is configured but unused, while turnover blending can leave more than `top_n` legacy positions. | Code inspection and schedule diagnostics | Define selection, transition holdings, and cash explicitly; report all three. |
| high | The fingerprint omits regime budgets, VIX thresholds, caps, cadence mode, and most selection parameters. Materially different strategies can share an identity. | `v3_fingerprint` | Hash the complete normalized spec plus data/universe fingerprints. |
| high | Monthly cadence first checks the configured weekday and then requires the execution session to be the month's first session. It therefore trades only when the first session happens to fall on that weekday, rather than monthly. | `build_target_schedule` branch and reproduced schedule | Make weekly and monthly scheduling mutually exclusive and test actual XNYS month boundaries. |
| high | The fixed 2026 technology list creates survivorship bias and requires code edits to update coverage. A simple session-indexed membership mask would still hide when a revision became knowable. | Catalog manifest says `frozen_static_ticker_universe` | Select from catalog-covered equities and accept versioned bitemporal membership events with stable `event_id`, `effective_from`, `effective_to`, and `known_at`. Missing complete evidence blocks any point-in-time or promotion claim. |
| high | A 35% turnover ceiling conflicts with a hard crisis gross ceiling: moving from 98% risk-on gross to 52% crisis gross requires at least 46% sell turnover. | Budget arithmetic and existing blend behavior | Risk-reducing sells required to meet gross/name caps are exempt from the rotation limit. Cap discretionary buys/rotations, then revalidate every portfolio invariant after blending. |
| high | Price pivots discard `available_at`; optional DL signals bind only `session`, without `generated_at` or `train_cutoff`. “Causal” therefore cannot be independently checked. | Scheduler and runner interfaces | Bind and validate bar availability before the next execution session. Require signal generation and training cutoffs for any optional model overlay. Provider-vintage evidence remains distinct from an assumed end-of-day timestamp. |
| high | The proposed budgets were formed after inspecting the same 2019–2026 sample on which they would be assessed. No preregistration, untouched holdout, trial count, or forward-shadow threshold exists. | Iteration history | Mark this challenger in-sample by construction. Require a preregistered future evaluation, recorded trial family, cost stress, and at least 126 shadow sessions before promotion can be considered. |
| medium | Persistent volatility hedges cost 0.35x initial capital, defensive hedges cost 0.03x, and modeled trading costs cost 0.26x. Semi-weekly turnover is 198x. | V3.0 sleeve attribution | Set risk-on volatility carry to zero, use weekly scheduled selection, and reserve volatility hedges for observed stress. Validate with no-put ablations and cost stress. |
| medium | There is no challenger/update protocol, data-freshness decision, drift threshold, or rollback rule. | Repository and UI inspection | Add a versioned readiness assessment: data, selection, replay, shadow, and promotion gates. Never auto-promote on recent performance. |
| medium | Regime attribution recomputes raw same-day regime labels rather than using the regime actually applied to each execution schedule; 244 of 1,631 evaluated sessions are mislabeled in the baseline. | Deterministic attribution comparison | Attribute by the applied schedule state carried forward from its execution session. |
| medium | Momentum percentile ranks are computed before the dynamic eligibility mask. Changing exclusions can therefore change the meaning of the blended score, especially when model scores are added. | Ranking dataflow inspection | Mask eligibility first, then compute cross-sectional ranks only among the eligible set at that decision time. |
| medium | The control plane still presents V2.1, exposes important evidence as raw JSON, and does not explain why a symbol is eligible, selected, or rejected. | Frontend/API inspection | Add a V3.1 decision dashboard with plain-language audit cards, universe funnel, regime budgets, update gates, and progressive disclosure. |

## Research decisions

- Nasdaq's official NDX methodology uses explicit eligibility, liquidity, ranking, and
  scheduled reconstitution rules. V3.1 mirrors the auditable shape of that process without
  claiming to reproduce NDX membership: [Nasdaq-100 methodology](https://indexes.nasdaqomx.com/docs/methodology_NDX.pdf).
- Alpaca's Assets API is a suitable future source for the current active/tradable coverage
  snapshot, but a current snapshot is not historical constituent evidence:
  [Alpaca Assets API](https://docs.alpaca.markets/us/reference/get-v2-assets-1).
- Adjusted equity bars must bind the adjustment policy because spin-offs and other corporate
  actions can change historical inputs: [Alpaca adjusted bars note](https://docs.alpaca.markets/us/changelog/optionally-adjust-bars-after-spin-offs).
- OCC states that theoretical option values need not match actual option prices. That makes
  the present synthetic overlay a scenario, not performance proof:
  [OCC data terms](https://www.theocc.com/data-subscriber-terms) and
  [Options Disclosure Document](https://www.theocc.com/company-information/documents-and-archives/options-disclosure-document).

## V3.1 invariants

1. Time is explicit. For an execution session `E`, the market-data decision session `D` is
   the immediately preceding XNYS session and `decision_cutoff` is the UTC open timestamp of
   `E`. Feature rows must have market session at or before `D`; their `available_at`, a
   membership event's `known_at`, and a signal's `generated_at` must all be strictly before
   `decision_cutoff`. A model's `train_cutoff` must be no later than the session before `D`
   (and may be earlier because of embargo). Nothing is allowed merely because it shares a
   date label with `D` or `E`.
2. `max_single_name` and gross budgets are hard ceilings. Insufficient capacity becomes cash.
3. Candidate coverage, bitemporal membership, eligibility, ranking, transition holdings, and
   final targets are separate states with diagnostics.
4. New equity columns in a valid catalog can become candidates without a code change;
   benchmark, hedge, index, and synthetic instruments cannot leak into the equity selector.
5. Selection requires finite price history and trailing median dollar volume. Missing volume
   fails closed for selection, not for unrelated benchmarks.
6. Membership records carry a stable `event_id`; the latest version known at the cutoff is
   selected before its effective interval is evaluated. Coverage is complete only when every
   candidate has explicit state at every decision. All bar, membership, and model timestamps are
   normalized to UTC and checked against the
   single `decision_cutoff` defined above; the replay records that cutoff in diagnostics.
7. The default performance artifact is generated without constructing a synthetic option.
   Synthetic options are separate opt-in scenario artifacts and cannot satisfy promotion gates.
8. Strategy identity binds the complete normalized spec, candidate coverage, membership
   evidence, model signal hash, catalog hash, strategy implementation, research runner, and
   backtest engine.
9. Update assessment is deterministic and monotone: missing/stale data or missing replay
   evidence can only hold or lower readiness. Historical outperformance cannot auto-promote.
10. Required de-risking sells take precedence over discretionary turnover limits. After every
   transition, single-name, sleeve, gross, and non-negativity constraints are revalidated.
11. The execution boundary remains dry-run-only and loopback-only. Strategy-risk pruning does
   not weaken authorization or order-submission controls.

## Proposed default policy

- Scheduled rebalance: weekly; emergency regime transition remains daily.
- Dynamic equity eligibility: at least 252 sessions of history, price at least $5, trailing
  63-session median dollar volume at least $10 million, and optional as-of membership true.
- Core selection: top 12 by the existing 21/63/126-session cross-sectional momentum score,
  50-day trend gate, and rank buffer for transition stability.
- Regime gross budgets `(core, volatility, put scenario, defensive)`:
  - risk-on: `(0.96, 0.00, 0.00, 0.02)`
  - neutral: `(0.82, 0.02, 0.00, 0.08)`
  - risk-off: `(0.55, 0.03, 0.00, 0.12)`
  - crisis: `(0.30, 0.07, 0.00, 0.15)`
- UVXY: zero outside crisis; 35% of the volatility sleeve in crisis.
- Target-delta cap: 35% gross per scheduled rebalance. Overnight price moves can make the replay
  engine's realized traded notional differ from this schedule-level diagnostic. Blending may retain transition
  holdings, which the UI must distinguish from the newly selected set. Sells required to meet
  a lower regime gross ceiling or a hard name cap are exempt from this discretionary limit.

These values are a falsifiable challenger, not a tuned winner. They must be compared with the
V3.0 no-put path, QQQ, and simple exposure-matched benchmarks before being retained.

## Failure model and recovery

- **Stale or partial catalog:** stop the affected selection and report failed eligibility;
  do not forward-fill membership or volume silently.
- **Too few eligible names:** allocate only what hard caps permit and retain cash.
- **Membership revision:** bind and display the snapshot hash; historical replay requires the
  original bitemporal events, including when each revision became knowable.
- **Strategy drift:** create a challenger version; do not mutate the active fingerprint.
- **Replay regression:** retain the last reproducible research candidate and mark the new
  version blocked from shadow.
- **UI/API artifact missing:** show an explicit unavailable state; do not fall back to a
  different version while labeling it V3.1.

## Non-goals

- No broker submission, paper promotion, live option trading, or automatic parameter tuning.
- No claim that the local 2026-selected catalog removes survivorship bias.
- No use of the synthetic put scenario in candidate performance or readiness decisions.
- No OOS claim for policy values proposed after viewing the 2019–2026 sample.

## Update and promotion protocol

The current V3.1 challenger is **in-sample / selection-biased by construction** and cannot
advance beyond research on its historical result. A later update is eligible for consideration
only when all of these gates pass:

1. **Data:** catalog hash and adjustment policy are bound; latest session is no more than five
   expected XNYS sessions stale; every decision input passes the availability check using
   observed provider-vintage timestamps. Assumed EOD timestamps do not satisfy this gate.
2. **Universe:** bitemporal membership coverage is complete for the evaluation interval and
   no decision uses an event with `known_at` after that decision.
3. **Preregistration:** challenger spec, baselines, primary metric, drawdown guardrail, cost
   stresses, and the complete trial family are frozen before the evaluation window begins. A
   local JSON timestamp is not proof of this boundary; its hash must be registered by a runner
   that cannot write to an external append-only or signed timestamp registry.
4. **Untouched evaluation:** net excess return after costs is positive on the preregistered
   future window; maximum drawdown is no more than five percentage points worse than the
   declared baseline; results survive 10 bps slippage; hard-cap breaches equal zero.
5. **Multiplicity:** all tried siblings and rejected parameterizations are recorded, but
   recording alone is not correction. One future evaluation window admits exactly one
   preregistered challenger. If a family has more than one candidate, its correction/selection
   rule must be preregistered and the selected winner must pass a new untouched confirmation
   window. A result selected from an unrecorded or uncorrected sweep fails regardless of its
   performance.
6. **Shadow:** at least 126 XNYS sessions of forward shadow complete with no provenance,
   availability, cap, or state-recovery violation.
7. **Promotion:** remains a separate human decision. Passing these gates never changes live or
   paper execution state automatically.

The repository currently has no trusted external timestamp registry. Its local evidence files
can exercise threshold diagnostics, but the independent-anchor gate therefore fails closed and
V3.1 cannot become promotion-eligible from local JSON alone.

## Merge gates

1. Focused regression tests prove hard caps, causal dynamic eligibility, membership masking,
   fingerprint sensitivity, and update-gate monotonicity.
2. Full Python tests, Ruff, strict mypy, frontend tests/typecheck/build all pass.
3. Deterministic no-put replay does not construct the synthetic series, binds
   catalog/spec/universe hashes, and compares V3.1 with V3.0 no-put,
   QQQ, cadence, hedge, and cost-stress ablations.
4. Independent design and code reviews leave no unresolved critical/high finding.
5. The frontend renders the audit, universe funnel, selected/transition holdings, update
   readiness, and limitations without relying on raw JSON for the primary decision.
