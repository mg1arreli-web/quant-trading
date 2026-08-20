# Strategy V3.1 iteration retrospective

**Iteration:** strategy audit, risk pruning, dynamic selection, and Strategy Lab UI

**Date:** 2026-08-19
**Outcome:** implementation complete; retain as a research challenger and do not promote.

## Intended versus delivered

| Objective | Delivered result |
|---|---|
| Audit the existing policy | Reproduced the old headline and separated the synthetic-put factor from the executable no-put path. Found non-hard name caps, incomplete causal-universe evidence, weak artifact identity, same-sample policy selection, and misleading promotion/UI states. |
| Prune excessive safety | Removed persistent risk-on volatility carry, increased core budgets, reduced scheduled cadence to weekly, and kept explicit stress hedges. Hard caps and forced de-risking remain non-negotiable. |
| Assess update potential | Added deterministic data, universe, preregistration, independent-anchor, untouched-evaluation, and 126-session shadow gates. Every gate currently fails closed; no local artifact can self-promote. |
| Replace the fixed stock list | Added catalog-driven eligibility, liquidity/price/history screens, momentum/trend ranking, rank buffers, sparse-listing support, and versioned bitemporal membership hooks. The current replay remains survivor-biased because historical known-at membership is unavailable. |
| Improve the frontend | Replaced the strategy dump with a decision-first Strategy Lab showing the headline decision, universe funnel, selected/transition holdings, regime budgets, update blockers, honest comparisons, and expandable provenance. |

## What the evidence changed

The intended result was not “a higher backtest number.” The corrected no-put V3.1 replay reaches
17.29% CAGR versus QQQ at 19.57%, with maximum drawdown of -32.26% versus -34.82%. Its paired
block bootstrap annual excess is -2.99%, with a 95% interval of [-15.96%, +12.51%] and only
39.0% positive draws. The defensible decision is therefore to keep the implementation as a
challenger, not to promote it.

Risk pruning recovered participation relative to the corrected V3.0 policy, but it did not make
the result statistically superior. The zero-hedge ablation improved same-sample CAGR while
worsening drawdown and stress behavior. The monthly ablation improved CAGR, drawdown, turnover,
and cost on this sample, but adopting it now would be after-the-fact selection. Monthly cadence
is the next single challenger to preregister for a future untouched window.

## Independent review findings closed

- unified the execution-open/decision-cutoff availability contract and rejected future bars or
  generated signals;
- made bitemporal membership resolution version-first and added candidate-by-decision coverage;
- separated every synthetic, legacy, and parameter-ablation artifact from the canonical path;
- made name, sleeve, gross, and rounded engine weights hard constraints, with required de-risking
  ahead of discretionary target-delta turnover;
- bound artifacts to full strategy, runner, and backtest-engine hashes;
- replaced self-reported readiness booleans and session counts with recomputed evidence while
  keeping the independent-anchor gate permanently closed without an external verifier;
- added a complete runtime API contract, metric roles, and fail-closed frontend states;
- prevented noncanonical hedge-scale and other parameter controls from overwriting the default
  artifact, and rejected regime budgets above 100% gross.

The final independent review reported no remaining critical, high, or medium findings.

## Merge-gate evidence

- final canonical replay completed with fingerprint
  `v3-dynamic-pruned-add3ec7fe3df82b5a2fe124c`;
- the artifact's strategy, runner, and engine SHA-256 hashes exactly match the current files;
- 286 Python tests passed; scoped Ruff and strict mypy passed;
- frontend tests, typecheck, and production build passed;
- browser smoke verified the current decision page, expandable evidence, and a 390 px layout with
  no horizontal overflow;
- the no-order submission scanner passed across 63 production Python files;
- the final independent code review was clean.

A subsequent cleanup retired the unreferenced V3.0 trainer whose signal files lacked V3.1
provenance fields and wrapped the two remaining legacy-script lines, so repository-wide Ruff now
passes. The frontend build still reports a non-blocking large-chunk warning (about 714 KB).

No commit or hook installation was performed. An expensive automatic hook would be a poor fit
for the multi-minute replay; the evidence ledger records the exact manual gates instead.

## Deferred risks and next gated stage

1. Obtain historical constituent events with stable event IDs, effective intervals, and
   independently verifiable `known_at` timestamps.
2. Replace assumed-EOD reconstructed availability with provider-vintage or otherwise anchored
   data evidence.
3. Register exactly one monthly-cadence challenger and its full family manifest before the next
   evaluation window using an external append-only or signed timestamp service.
4. Evaluate the preregistered challenger on an untouched cost-stressed window, then collect at
   least 126 expected XNYS shadow sessions from chained, externally anchored records.
5. Only after all gates pass, perform a separate human promotion review. Do not auto-promote and
   do not connect this research path to order submission.

## Durable lesson

The main improvement was making uncertainty and provenance visible in the product contract. A
dynamic selector is only genuinely dynamic when membership, availability, sparse history, and
code identity are reproducible at each decision. Likewise, reducing hedges is only an honest
improvement when the resulting participation, drawdown, turnover, and selection bias are shown
together.
