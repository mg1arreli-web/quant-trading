# Full Activation Profile — Plan & Multi-Horizon Results

**Branch:** `codex/full-activation`  
**Date:** 2026-07-21  
**Motivation:** V2.1 lagged broad markets largely because it stayed under-invested (60% gross cap, 50% risk-off scale, monthly cadence). This branch freezes a more offensive research profile and measures 1m / 6m / 3y / ~6y windows.

## Profile

| Parameter | V2.1 default | Full activation |
|---|---:|---:|
| `strategy_id` | `diversified-risk-v2.1` | `diversified-risk-full-activation` |
| Cadence | monthly | **weekly** |
| Max gross | 60% | **98%** |
| Risk-off scale | 50% | **90%** |
| Single-name cap | 20% | **25%** |
| Trend gate | off | off |
| Inverse-vol sizing | on | on |
| Risk state | on | on |

Sleeve budgets keep the V2.1 mix, rescaled to sum to 98%.

- Code: `full_activation_spec()` in `src/quant_trading/strategy/v2.py`
- Replay: `scripts/run_full_activation_research.py`
- Artifact: `data/strategy-full-activation-research.json`

## Data & costs

- Catalog: `alpaca-iex-v2-25-2021-05-21-to-2026-07-20-contiguous`
- End: 2026-07-20
- Costs: 5 bps slippage, `$0.005/share`, `$1` minimum, cash 0%
- **six_years** = full contiguous sample from 2021-05-21 (~5.16y), not a pure 6.00y block

## Multi-horizon results

| Horizon | Full activation | V2.1 | SPY 98% weekly | QQQ 98% weekly |
|---|---:|---:|---:|---:|
| **1 month** (from 2026-06-20) | **+1.98%**, DD **-1.29%**, Sharpe 3.93, gross 98% | +1.29%, DD -0.68%, Sharpe 4.32, gross 60% | -0.61%, DD -2.28% | -5.71%, DD -5.80% |
| **6 months** (from 2026-01-20) | **+7.22%**, DD **-5.02%**, Sharpe 1.58, gross 97% | +2.92%, DD -3.05%, Sharpe 1.11, gross 55% | +7.72%, DD -8.71% | +12.07%, DD -11.47% |
| **3 years** (from 2023-07-20) | **+55.2%**, DD **-13.2%**, Sharpe 1.41, gross 97% | +28.5%, DD -5.76%, Sharpe 1.48, gross 57% | +67.5%, DD -18.4% | +81.6%, DD -22.3% |
| **~6 years** (from 2021-05-21) | **+64.7%**, DD **-17.5%**, Sharpe 0.85, gross 86% | +33.3%, DD -9.42%, Sharpe 0.96, gross 47% | +87.5%, DD -24.1% | +113.1%, DD -34.4% |

### Ablation: turn risk-state off (full activation)

| Horizon | With risk-state (90% scale) | No risk-state |
|---|---:|---:|
| 1 month | +1.98% / -1.29% | +1.98% / -1.29% |
| 6 months | +7.22% / -5.02% | +7.58% / -5.12% |
| 3 years | +55.2% / -13.2% | +57.4% / -14.1% |
| ~6 years | +64.7% / -17.5% | +65.9% / -18.9% |

Risk-state still helps a little on drawdown at multi-year horizons; most of the return lift vs V2.1 comes from **higher gross + weekly cadence**.

## Decision summary

| Check | Result |
|---|---|
| More offensive than V2.1 | **yes** (gross, risk-off scale, cadence, name cap) |
| Higher return than V2.1 on 1m/6m/3y/~6y | **yes on all four** |
| Higher return than SPY 98% | **only 1 month**; trails on 6m/3y/~6y |
| Shallower DD than SPY 98% | **yes on all four** |

## Interpretation

1. Hypothesis supported: V2.1 was too defensive; full activation recovers a large share of market participation.  
2. Tradeoff is explicit: ~2× the multi-year return of V2.1, with roughly 2× the drawdown depth.  
3. Still not a pure equity replacement: multi-year return still trails near-full SPY/QQQ.  
4. Research-only; no plan/dry-run/order authorization.  
5. Same structural limits: IEX feed, 2026-selected universe, contiguous history from 2021-05-21.

## Next gated options

- Keep V2.1 as defensive cohort and full-activation as aggressive cohort.  
- Intermediate 80% gross / 0.70 risk-off if a middle risk target is desired.  
- Forward-shadow both instead of in-sample winner picking.
