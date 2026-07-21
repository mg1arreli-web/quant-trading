# Backtest Weakness Analysis

**As of:** 2026-07-20
**Data:** Alpaca IEX daily bars, `ALL` adjustment, 2023-06-15 through 2026-07-20
**Clock:** D-1 information, next XNYS open execution, same-day close mark
**Scope:** diagnosis of the existing seven-name equal-weight and 20-session momentum paths

## Decision

The current momentum shadow is not a viable strategy candidate. Its weakness is not explained by
transaction costs alone: it combines a short, reversal-prone signal with daily rebalancing, silent
under-allocation after weight caps, concentrated bets, and no enforced turnover limit. The equal-weight
path is a useful baseline, but not a diversified portfolio: all seven names share a growth/technology
risk cluster, and two ex-post winners produced half of the three-year gain.

V2.0 must therefore change the decision contract and portfolio construction before adding more
signals. The required changes are explicit HOLD versus REBALANCE actions, a calendar-aware cadence,
typed sector and macro sleeves, slower multi-horizon trend, within-sleeve risk allocation, and
content-addressed parameters and universe membership.

## Weak Periods

| Strategy | Window | Strategy | SPY at 60% | QQQ at 60% | Diagnosis |
|---|---|---:|---:|---:|---|
| Equal-weight maximum drawdown | 2024-12-18 to 2025-04-08 | **-18.21%** | -10.61% | -13.66% | Market selloff plus concentrated growth beta; recovery took until 2025-07-11. |
| Momentum maximum drawdown | 2024-12-18 to 2025-04-30 | **-17.53%** | -4.41% | -6.33% | Most loss was not contemporaneous market beta; recovery took until 2025-09-16. |
| Equal-weight worst 20 sessions | 2024-07-11 to 2024-08-07 | **-10.61%** | -4.59% | -8.28% | All seven names fell; NVDA and TSLA each lost about 27% unscaled. |
| Equal-weight worst relative 20 sessions | 2026-05-28 to 2026-06-25 | **-7.94%** | -1.21% | -0.93% | A universe-specific common drawdown, not a broad crash. |
| Momentum worst 20 sessions | 2025-04-02 to 2025-04-30 | **-7.39%** | -0.54% | +0.63% | TSLA rose 5.04% close-to-close, while timing it cost the strategy 7.54 percentage points. |
| Momentum early failure | 2023-07-10 to 2024-01-04 | **-13.69%** | +4.45% | +5.27% | Five of seven names rose, rejecting a market-only explanation. |

In the latest six-month view, equal-weight drew down 10.18% from 2026-01-27 through 2026-03-30.
Momentum drew down 7.80% from 2026-05-14 through 2026-07-08 and had not recovered by 2026-07-20.

## Concentration And Contribution

The equal-weight portfolio's three-year `+59.63%` return was not broadly distributed:

| Symbol | Contribution |
|---|---:|
| NVDA | +17.09pp |
| GOOGL | +12.91pp |
| META | +7.80pp |
| TSLA | +7.41pp |
| AAPL | +7.08pp |
| AMZN | +6.70pp |
| MSFT | +0.65pp |

NVDA and GOOGL supplied 50.3% of total gain. This is material survivorship and selection exposure,
because the universe was frozen using current surviving leaders rather than point-in-time membership.

During the equal-weight maximum drawdown, TSLA contributed `-5.66pp`; AMZN plus TSLA contributed
`-7.95pp`. Although TSLA and NVDA were only 28.6% of risky notional, they explained 42.3% of full-period
variance and 46.3% during the maximum-drawdown interval. Average pairwise correlation rose from 0.422
over the full sample to 0.563 in that drawdown. Equal notional weights were not equal risk.

Momentum was even more fragile. TSLA contributed `-9.88pp`, or 56.4%, of its maximum drawdown while
average gross exposure was only 28.1%. Cross-sectional correlation was 0.706 in that interval, so
holding fewer names did not create diversification.

## Signal Failure

The 2025-04 TSLA sequence is a concrete reversal failure:

- TSLA rose 5.27% on 2025-04-02 while the strategy held none.
- The strategy entered at the 20% cap on 2025-04-03; TSLA fell 10.42% on 2025-04-04.
- It exited on 2025-04-07, re-entered on 2025-04-08, then exited at the 2025-04-09 open and missed a
  21.15% open-to-close rebound.
- It still held 20% on 2025-04-21 when TSLA fell 5.77%, then exited before the following rebound.

Across three years, momentum gained `+50.99pp` from overnight movement on old holdings but lost
`-23.54pp` from open-to-close movement on newly selected target holdings; costs removed another
`-8.12pp`. This does not prove a future negative edge, but it rejects the claim that the current
20-session score has demonstrated next-open-to-close predictive value.

Regime decomposition reaches the same conclusion. Momentum was useful mainly when SPY was above its
lagged 100-session mean and realized volatility was low. It returned about `-14.25%` over sessions
where SPY had been below that mean, versus about `+2.45%` for 60%-exposure SPY. Passive de-risking from
"no positive scores" is not an effective regime control.

## Allocation, Turnover And Costs

The current momentum function normalizes scores and then truncates each weight at 20% without
redistributing the remainder. Over three years:

- mean target gross was 46.79%, versus 51.30% feasible under the same positive-score set;
- 406 of 752 sessions had avoidable unallocated risk budget;
- 365 sessions had at least three positive signals and could have reached 60% gross;
- 53 sessions were fully in cash, and only about 29% reached 60% gross;
- the portfolio averaged 4.13 names but only 3.29 effective holdings.

Momentum turnover was `87.72x`: 11.66% daily on average, 9.53% median, and 29.31% at the 95th
percentile. It exceeded the configured 20% daily limit on 111 sessions because the backtester records
turnover but does not enforce that limit. The selected name set changed on 49.1% of adjacent sessions.

Costs matter, but are not the primary cause:

| Strategy/window | Net return | Zero-cost return | Terminal drag |
|---|---:|---:|---:|
| Equal-weight, three years | +59.63% | +66.66% | 7.04pp |
| Momentum, three years | +19.33% | +28.61% | 9.28pp |
| Equal-weight, six months | +2.60% | +3.21% | 0.61pp |
| Momentum, six months | -2.59% | -1.48% | 1.11pp |

About 93.1% of equal-weight's `$5,651.96` modeled cost came from minimum commissions caused by daily
mechanical rebalancing. Momentum paid `$8,166.43`, including about `$4,797.71` slippage. Weekly-only
diagnostics reduced equal-weight turnover from `5.77x` to `2.75x` and momentum turnover from `87.72x`
to `42.66x`. These are in-sample diagnostics, not a cadence selection result.

## Root Causes And Required Controls

| Layer | Root cause | V2.0 control |
|---|---|---|
| Universe | Seven current growth leaders; correlated and survivorship-biased | Frozen typed industry and macro sleeves; forward shadow from selection date |
| Signal | 20-session cross-sectional score reverses quickly | 63/126-session time-series trend; no short-term rank chasing |
| Allocation | Post-normalization cap silently leaves cash | Feasible capped allocation within explicit sleeve budgets |
| Cadence | Daily target reset creates noise and minimum commissions | First XNYS session of week; explicit HOLD on all other sessions |
| Risk | Exposure falls only when scores are negative | Lagged SPY trend and realized-volatility risk state; deliberate cash reason code |
| Execution | Configured turnover limit is not a replay constraint | Turnover and cost gates in evaluation; paper planning remains blocked until enforced |
| Evidence | No per-name replay attribution in result object | Persist decision action, reason, targets, trades and contribution-ready state |

## Evidence Limits

All return paths above are deterministic replays of one historical sample, not live fills or
independent experiments. IEX is a single-exchange feed; benchmark costs are not modeled in the old
report; cash earns 0%; the universe is selected with 2026 knowledge. The attribution reconstruction
matched every backtest terminal value within `1e-6`, but causal claims still require forward evidence.
