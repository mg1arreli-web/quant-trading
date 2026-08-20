# Strategy V3.1 audit implementation results

**Decision:** retain `nasdaq-tech-dynamic-v3.1` as a research challenger. Do not promote.

**Generated:** 2026-08-19

**Default artifact:** `data/strategy-v3-1-dynamic.json`
**Catalog:** `yf-v3-38-2019-07-01-to-2026-07-31`

## What changed

- Removed the synthetic QQQ put from the default dataflow. It is neither constructed nor
  used in equity, bootstrap, regime, attribution, or subperiod results.
- Replaced code-bound portfolio selection with a catalog-driven dynamic equity selector:
  252-session history, $5 minimum price, 63-session median dollar volume of at least $10
  million, 21/63/126-session momentum ranking, 50-day trend, and a rank buffer.
- Added versioned bitemporal membership support (`event_id`, `effective_from`, `effective_to`,
  `known_at`). The latest version known at the decision cutoff is resolved before its effective
  interval is applied. The
  current catalog lacks that history, so it is explicitly labeled `catalog_coverage_only`.
- Made the 12% single-name, sleeve, and regime gross budgets hard. Capacity shortfalls stay cash;
  required de-risking sales take precedence over the discretionary turnover limit.
- Fixed monthly cadence, full strategy/data/universe fingerprinting, bar/model availability
  checks, eligibility-before-ranking, and applied-regime attribution.
- Added deterministic update gates and a decision-first Strategy Lab UI.

## Honest same-sample replay

Evaluation: 2020-02-03 through 2026-07-31, initial capital $100,000, 5 bps slippage,
$0.005/share, $1 minimum commission, zero cash return.

| Path | CAGR | Sharpe | Max DD | QQQ corr | Beta | IR vs QQQ | Turnover | Costs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **V3.1 dynamic-pruned, no put** | **17.29%** | **0.827** | **-32.26%** | 0.610 | 0.543 | -0.114 | 91.78x | $14,298 |
| QQQ 99% | 19.57% | 0.844 | -34.82% | 1.000 | 0.990 | — | 0.04x | $82 |
| QQQ 60% | 12.05% | 0.838 | -22.15% | 1.000 | 0.594 | — | 0.94x | $151 |

V3.1 modestly reduces maximum drawdown relative to near-full QQQ but trails its CAGR and has
negative information ratio. The paired 20-session block bootstrap estimates annual excess at
-2.99%, 95% interval [-15.96%, +12.51%], with only 39.0% of draws positive. This is not
performance evidence for promotion.

## Why the old headline was rejected

The reproduced V3.0 artifact reported 31.12% CAGR only after applying a theoretical synthetic
put factor. The same engine path without that factor produced 13.19% CAGR. The put supplied a
1.59x factor gain, while the source had no executable option quotes, multiplier/contract
ledger, settlement handling, or cash-funded roll. Separately, the intended 12% equity cap was
breached on 44 schedule decisions, reaching 32% in one name.

## Risk pruning result

The challenger removes persistent risk-on volatility carry, raises core participation in weak
regimes, uses weekly rather than semi-weekly scheduled selection, and retains stress hedges.

| Sleeve | Contribution (x initial capital) |
|---|---:|
| Dynamic technology core | +1.9375 |
| Volatility hedge | -0.1215 |
| Defensive hedge | -0.0082 |
| Transaction costs | -0.1430 |
| Synthetic put | **not constructed** |

This is meaningfully less defensive than V3.0, but turnover and drawdown remain material. The
change is therefore a transparent risk/participation trade, not an improvement claim.

## Same-sample ablations

| Diagnostic path | CAGR | Max DD | Turnover | Costs |
|---|---:|---:|---:|---:|
| V3.1 weekly, current hedge budget, 5 bps | 17.29% | -32.26% | 91.78x | $14,298 |
| V3.1 weekly, **zero hedge**, 5 bps | 18.91% | -33.30% | 83.90x | $12,108 |
| V3.1 **monthly**, current hedge budget, 5 bps | 19.72% | -25.96% | 27.07x | $4,797 |
| V3.1 weekly, current hedge budget, **10 bps** | 16.45% | -32.68% | 91.79x | $21,600 |
| Corrected V3.0 policy, weekly, no put | 11.92% | -27.17% | 99.44x | $13,216 |

The zero-hedge path recovers 1.62 percentage points of CAGR but gives back 0.74 percentage
points of maximum drawdown protection and is worse in the 2025 tariff stress slice. Monthly
looks materially better on this same sample, with far lower turnover, but choosing it now would
be another after-the-fact selection. It should be the single preregistered cadence challenger in
a future untouched window, not silently substituted into V3.1.

## Latest dynamic selection snapshot

Decision 2026-07-30 for execution 2026-07-31:

- catalog candidates: 26;
- eligible after history/price/liquidity: 26;
- selected by current rank/trend/buffer: AAPL, ADBE, CRM, CRWD, MSFT, PANW;
- 12 transition holdings remained because the 35% scheduled target-delta limit phases exits;
- hard-cap breaches: 0;
- bar timestamps: assumed EOD for this later-downloaded yfinance catalog, not provider-vintage proof;
- membership evidence: catalog coverage only, not point-in-time constituent proof.

Candidate coverage can now be updated without editing strategy code:

```bash
.venv/bin/python scripts/v3/fetch_v3_data.py --equity-universe path/to/symbols.csv
```

The CSV requires a `symbol` column. A current list expands future coverage, but it does not
retroactively create historical known-at membership evidence.

## Update readiness

Every promotion gate is currently blocked:

1. catalog is 13 expected XNYS sessions stale and has only assumed-EOD availability timestamps;
2. bitemporal constituent evidence is absent;
3. the challenger was chosen after viewing the same historical sample;
4. local JSON hashes have no independent append-only/signed time anchor, so they cannot prove
   preregistration timing;
5. no untouched preregistered evaluation/cost-stress result exists;
6. forward shadow is 0 of the required 126 sessions.

Passing all gates would only make the strategy eligible for a human promotion review. It can
never auto-promote or enable order submission.

## Reproducibility

```bash
.venv/bin/python scripts/v3/run_v3_research.py \
  --tag dynamic-pruned \
  --out data/strategy-v3-1-dynamic.json
```

The focused regression suite covers hard single-name/sleeve/gross caps, code-bound
fingerprinting, membership revision and candidate-by-decision completeness, sparse IPO history,
real monthly cadence, future-data rejection, model-signal cutoffs, isolated scenario artifacts,
complete API validation, and evidence-derived update gates.

## Remaining limitations

- The local equity coverage is still a 2026-selected list and therefore survivorship-biased.
- The proposed risk budgets were informed by the same sample; no OOS claim is possible.
- Daily yfinance adjusted bars are single-source research data.
- Cash earns zero; tax, borrow, market impact, and capacity are not modeled.
- Synthetic option scenarios remain non-promotable until replayed from executable chain data.
- No live fills or forward shadow evidence exist.
