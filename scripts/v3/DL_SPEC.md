# Historical V3.0 Deep-Learning Signal Task (WSL)

> **Superseded research specification.** The original trainer was retired because its output lacks
> the V3.1 `generated_at` and `train_cutoff` provenance fields and is rejected by the current runner.
> Keep this document only to explain the negative V3.0 DL experiment; do not use it as a current
> training or promotion protocol.

## Data
`~/quant_v3/data/bars.parquet`: columns session(UTC), symbol, open, close, volume, available_at.
40 symbols, XNYS sessions 2019-07-01..2026-07-31. `VIX` is the ^VIX index (volume 0).

## Objective
Predict **forward 5-session close-to-close returns** for the 26 tech_core symbols, cross-sectionally.
Signals will drive a semi-weekly (Tue/Fri) rebalancing strategy, so the 5-session horizon matches
the average holding period. Output a **cross-sectional rank score in [0,1]** per (session, symbol).

## Universe
tech_core (predict these only):
AAPL MSFT NVDA GOOGL AMZN META TSLA AVGO AMD QCOM INTC MU MRVL TSM ASML KLAC LRCX AMAT TXN
CRM ORCL ADBE NFLX PANW CRWD SMCI

Feature inputs may use ALL 40 symbols (VIX, QQQ, SPY, hedges) as context.

## Features (per session T close, per tech symbol; use only data <= T)
Return/vol: r_1d, r_5d, r_10d, r_21d, r_63d, r_126d; realized vol 5/10/21/63d; skew & kurt 21d;
max/min daily return 21d; gap between close and next-day open average 21d (overnight drift).
Trend: close/SMA(10,21,50,100) - 1; SMA10/SMA50 - 1; 52-week-high distance.
Momentum ranks: cross-sectional percentile rank of r_21d and r_63d within tech universe.
Volume: vol z-score 21d (vs 63d), 5d/21d volume ratio.
Vol-of-vol: 5d std of 21d realized vol.
Macro context (same for all symbols at T): VIX level, VIX 5d/21d ratio, VIX 21d z-score (252d),
QQQ r_5d/r_21d, QQQ close/SMA50-1, SPY-QQQ relative strength 21d, tech-universe average r_21d,
tech-universe dispersion (cross-sectional std of r_21d), hedges: GLD r_21d, TLT r_21d, UUP r_21d.
Calendar: day-of-week, month, quarter-end flag.

## Target
y = forward 5-session return from close[T] to close[T+5]. For ranking loss, also cross-sectional
rank of y within the tech universe at T.

## Walk-forward protocol (STRICT, no leakage)
- Train window: rolling/expanding. Refit every 63 sessions (quarterly).
- First train: sessions through 2020-12-31. First prediction: 2021-01-04 onward.
- At refit T: train only on rows with target session <= T-5 (embargo 5 sessions), features <= T.
- Standardize features using training-window statistics only.
- Predict every session from 2021-01-04 to 2026-07-24 (T+5 must exist).

## Models (ensemble)
1. LightGBM regressor (huber), ~300 trees, lr 0.03, num_leaves 31, feature_fraction 0.8,
   bagging 0.8, early stop 40 on a 63-session validation tail of the training window.
2. sklearn HistGradientBoostingRegressor (similar budget).
3. Small torch MLP (2 hidden layers 128/64, GELU, dropout 0.1), 30 epochs, Adam 1e-3,
   batch 4096, standardized inputs, MSE on winsorized target.
Ensemble = average of per-model cross-sectional percentile ranks (equal weight).

## Outputs (in ~/quant_v3/out/)
- `signals.csv`: columns `session,symbol,score` (session = date T, UTC ISO; score in [0,1],
  cross-sectional rank of ensemble prediction at T). One row per (session, tech symbol),
  sessions 2021-01-04..2026-07-24.
- `dl_metrics.json`: per-year and full-sample rank IC (Spearman corr of score vs realized
  forward-5d return), long-short quintile 5d return spread (annualized), hit rate,
  model timings, torch/lightgbm versions.
- `train_log.txt`: refit dates, validation losses.

## Constraints
- Deterministic seeds (42). CPU only (no GPU). 20 cores available: use n_jobs=-1 for LightGBM.
- No lookahead: a grader will verify that score at T correlates with FUTURE returns only.
- Keep memory < 12GB. Print progress per refit.
- If torch install is broken, skip the MLP and ensemble the other two; note it in dl_metrics.json.
