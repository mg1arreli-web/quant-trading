# Strategy V3.0 Results

> **Superseded by the 2026-08-19 V3.1 audit.** The 31.1% headline depends on a
> non-executable synthetic-put scenario, while the engine-only path produced 13.2% CAGR and
> the intended 12% single-name cap was breached 44 times. Do not use this document as
> promotion evidence. See `STRATEGY_V3_1_AUDIT_AND_DESIGN.md` and
> `STRATEGY_V3_1_RESULTS.md`.

**Decision:** `nasdaq-tech-hedge-v3` (balanced candidate) is eligible for forward shadow.
It is not validated alpha, not promoted to `plan` or `dry-run`, and cannot submit orders.

## Primary Metrics (2020-02-03 → 2026-07-31, 1,638 sessions)

| Path | Net return | CAGR | Sharpe | Sortino | Max DD | QQQ corr | Beta | Up cap | Dn cap | IR vs QQQ | Turnover | Costs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **V3 candidate** | **+478%** | **31.1%** | **1.46** | **2.40** | **-16.7%** | **0.22** | **0.17** | 0.51 | 0.37 | **+0.29** | 198x | $25.7k |
| V3 aggressive | +704% | 38.0% | 1.42 | 2.23 | -23.5% | 0.29 | 0.29 | 0.68 | 0.51 | +0.49 | 219x | $28.0k |
| V3 no-put (engine only) | +123% | 13.2% | 0.70 | 1.03 | -28.5% | 0.44 | 0.36 | 0.62 | 0.61 | -0.26 | 198x | $25.7k |
| QQQ 99% | +218% | 19.6% | 0.84 | 1.12 | -34.8% | 1.00 | 0.99 | 0.99 | 0.99 | — | 0.04x | $82 |
| QQQ 60% | +109% | 12.1% | 0.84 | 1.11 | -22.2% | 1.00 | 0.59 | 0.60 | 0.60 | — | 0.94x | $151 |

Costs: 5 bps slippage, $0.005/share, $1 minimum commission, zero cash return.

## Bootstrap (paired 20-session circular blocks, 10,000 draws, seed 20260802)

| Candidate | Observed annual excess | 95% CI | P(excess > 0) |
|---|---:|---:|---:|
| V3 candidate | +7.65% | [−10.6%, +28.7%] | 80.6% |
| V3 aggressive | +13.84% | [−5.6%, +35.5%] | 92.0% |

The aggressive variant's CI nearly excludes zero; the balanced variant's CI crosses zero
but the probability of positive excess is high.

## Sub-Period Performance

| Period | V3 candidate | QQQ | Excess | Notes |
|---|---:|---:|---:|---|
| Crash + recovery 2020 | +53.6% | +44.0% | +9.6% | Put overlay + VIX hedge captured tail |
| Bull 2021 | +23.3% | +27.4% | −4.1% | Cost of hedging in a calm bull |
| Bear 2022 | −9.5% | −32.6% | **+23.1%** | Regime + hedges protected capital |
| AI bull 2023–2026 | +237.1% | +163.7% | **+73.5%** | Participated and exceeded |
| Tariff stress 2025 | −6.3% | −11.7% | +5.4% | Emergency derisk + put alpha |

## Sleeve Attribution (× initial capital, candidate)

| Sleeve | Contribution |
|---|---:|
| Tech core | +1.61 |
| Volatility hedge (VIXY/UVXY) | −0.35 |
| Defensive hedge | −0.03 |
| Put overlay (factor gain) | +1.59 |
| Transaction costs | −0.26 |

The put overlay and tech core are the primary alpha sources. The vol hedge's −35% carry
is the insurance premium; it paid off in 2020, 2022, and 2025.

## Cadence Sensitivity

| Cadence | CAGR | Sharpe | Max DD | QQQ corr | Turnover | Costs |
|---|---:|---:|---:|---:|---:|---:|
| Weekly | 31.0% | 1.51 | -21.1% | 0.31 | 122x | $15k |
| **Semi-weekly** | **31.1%** | **1.46** | **-16.7%** | **0.22** | 198x | $26k |
| Monthly | 31.8% | 1.51 | -24.7% | -0.23 | 7x | $0.8k |

Semi-weekly achieves the shallowest drawdown (−16.7%) and lowest correlation (0.22),
justifying the user's requested cadence.

## Parameter Robustness (top_n × vix_stress grid, 12 combinations)

All combinations: CAGR 30–37%, Sharpe 1.43–1.55, QQQ correlation 0.16–0.22.
No knife-edge behavior; the response surface is smooth.

## Cost Stress (slippage sensitivity)

| Slippage | CAGR | Sharpe | Max DD |
|---|---:|---:|---:|
| 0 bps | 33.2% | 1.54 | -16.5% |
| 5 bps (baseline) | 31.1% | 1.46 | -16.7% |
| 10 bps | 29.1% | 1.38 | -17.4% |
| 20 bps (4× pessimistic) | 25.0% | 1.21 | -19.3% |

Even at 4× baseline slippage, the strategy outperforms QQQ (19.6%).

## Deep-Learning Overlay (negative result)

| Signal | Blend | CAGR | Sharpe | Max DD | IR |
|---|---:|---:|---:|---:|---:|
| None | — | 31.1% | 1.46 | -16.7% | 0.29 |
| Ensemble (3-model) | 30% | 28.5% | 1.38 | -17.8% | 0.22 |
| HistGBR-only | 30% | 29.2% | 1.41 | -17.4% | 0.24 |
| HistGBR-only | 50% | 26.8% | 1.35 | -17.7% | 0.17 |

DL blending consistently degrades performance (consistent with weak IC ≈ 0.004).
It is not included in the default. Historical local outputs are audit-only; the trainer was retired
because its output does not satisfy the V3.1 signal-provenance contract.

## Readiness Screens

| Screen | Result |
|---|---|
| CAGR > QQQ CAGR | pass (31.1% vs 19.6%) |
| Sharpe > QQQ Sharpe | pass (1.46 vs 0.84) |
| Max DD < 0.6 × QQQ Max DD | pass (−16.7% vs −34.8%) |
| QQQ correlation < 0.5 | pass (0.22) |
| QQQ beta < 0.5 | pass (0.17) |
| Downside capture < 0.6 | pass (0.37) |
| Bootstrap P(excess > 0) > 0.70 | pass (0.81) |
| Cost stress (10bps) CAGR > QQQ | pass (29.1% vs 19.6%) |
| Parameter grid stable | pass (12/12 beat QQQ) |
| Promote beyond research | **false** |
| Ready for forward shadow | **true** |

## Artifacts

- `data/strategy-v3-candidate.json` — balanced candidate (default spec)
- `data/strategy-v3-aggressive.json` — aggressive sibling
- `data/strategy-v3-base.json` — initial base (pre-budget-tuning)
- `data/v3_signals.csv` — DL ensemble signals
- `data/v3_signals_histgbr.csv` — HistGBR-only signals
- `data/v3_dl_metrics.json` — DL pipeline metrics
- `docs/figures/v3_overview.png` — 4-panel chart
- `src/quant_trading/strategy/v3.py` — implementation
- `scripts/v3/run_v3_research.py` — reproducible runner

## Evidence Limits

Single historical sample, yfinance single-source auto-adjusted bars, 2026-selected universe
(survivorship bias), zero cash yield, synthetic put marks (not actual fills), same-sample
regime thresholds and sleeve budgets. No live fills. Forward shadow required before any
paper-path design review.
